# Local integration status

This review combines the optimized `31e6ef8` tree with the recovered Phases 5–8 patch against `9495bfc`. Both downloaded archives and the patch matched the SHA-256 manifest. All 135 regular files matched the reconstructed tree. The archive omitted the unrelated ancestral `tatus` file, which the patch leaves untouched. The working tree contains the integration for review.

## What changed

The three-way comparison found 28 paths changed on both sides, including two independently added guides. The merged loader keeps canonical disk identities for writable drafts and accepts unsaved editor buffers within a workspace. Parser and Lua state are released after each traversal. The shared analysis snapshot builds its index and coverage on demand. Executable parsing and PATH lookups are scoped to one check. The schema cache uses the path and modification time of the installed stub for offline Lua analysis. Live descriptions bypass it.

The journal supports interrupted multi-file writes and detached temporary trials. Both paths use the same locked staging, publication and recovery checks. The CLI, Textual session, appearance controls and live workspace share the original review or trial paths. The pygls server stays optional. The native host retains the optimized event loop and cleanup and now manages up to three private surfaces. See [architecture](ARCHITECTURE.md) and the [source tour](LEARNING_MAP.md).

## Verification on Arch Linux

- Python 3.14.10 on x86_64, kernel 7.3.8-arch1-1, Hyprland 0.57.2-4, Intel i915, one 1920×1200 panel. All write tests used fixtures. The 98 regular file hashes under the active Hyprland configuration directory matched before and after. None of its 288 symbolic links or their target files had a change time during verification. No external AI calls or desktop reloads were part of the test.
- All **379** tests passed in the checkout and again against the clean installed wheel outside the checkout, with no failures or skips. This retains the 339 local cases and 33 additional recovered cases and adds seven integration regressions. The tests require local Unix sockets. A restricted process sandbox caused socket and asyncio timeouts and a skip. The complete run used a disposable home, private XDG paths and no host compositor connection.
- Coverage.py with branch tracking and its subprocess patch measured 6,683 of 8,515 statements (78.49%), 2,505 of 3,786 branches (66.16%) and 74.69% combined. Storage reached 93% combined, workspace 87%, trial 79% and LSP 71%. This excludes the separate GPU, native C and editor UI runs. The earlier 85% goal remains open.
- The wheel and source distribution built from the integrated tree. Package contents and dependency checks passed. Two clean minimal installs and their repeat-install checks passed.
- Ruff and mypy passed on the project and all 58 production Python modules respectively. Mypy skips unavailable import stubs only for system PyGObject. The native tests exercised GTK clients using system Python.
- The transaction tests cover controller termination, watchdog loss, confirmation and expiry, device and inode conflicts, changed permissions, failed publication, multi-file rollback, symlink replacement and damaged backups. A private Hyprland session with a canonical Lua fixture reported gaps of 3, then 9 during the trial, then 3 after verified rollback.
- Stdio tests exercise initialization, edits, diagnostics, completion, hover, navigation, code actions, cancellation and shutdown. Neovim 0.13 and Code OSS 1.138 tested diagnostics, hover, completion and an unsaved correction with no disk update. The Code OSS extension ran in a trusted throwaway profile on Xvfb with the wheel executable selected explicitly. Kitty accepted a thumbnail and a scoped deletion on a separate virtual display.

## Integration evidence and limits

The signed Arch bundle supplied wlroots 0.20.2 and libliftoff 0.5.0 for the user-local host build without system packages. The build manifest and executable hashes were checked against the source and private dependencies. The previous venv fallback was not selected.

| SHA-256 input | Digest |
| --- | --- |
| `eidolon/host.c` | `3bc14b268ba20afb7c76b7ed3e1ae2c85a213b1fd48618aceafbcf3f1cbb24aa` |
| Compiled host on this machine | `b4347284b9460b23c44097975f4cf29c71b542c5d63cfb58823a0291cf85c4ae` |

- The GPU probe rendered on `/dev/dri/renderD128`. Nine real before/after pairs differed visibly. Three virtual outputs with a negative origin, a rotated 1.5× screen and a vertically placed screen yielded 2240×1880 logical pixels. Cropping the rotated output yielded 800×1280. The animation verifier checked eight 640×400 PNGs and visible movement. A paired recording produced 16 files. No physical output topology was changed. There is no mirroring, continuous video recording or proof of physical scanout.
- At 1280×800, the live verifier produced 26 frames in one child, with a 2.05 s cold frame and 314 ms median / 332 ms p95 over 22 warm saves. A separate two-output run killed only the identified nested Hyprland, refreshed and verified a new child. Across three sessions the tracked descendants exited and the owner returned to four descriptors. This is short-run evidence.
- Twelve invalid-device starts passed with address, undefined-behavior and leak sanitizers. The previously reported 456-byte invalid-device leak did not recur. Real GPU shutdown still produced a **139,779-byte process-exit LeakSanitizer report** with direct allocations in Mesa EGL. A separate program using only wlroots renderer creation and destruction reproduced the identical result with both one and ten cycles. A pre-unload leak check returned zero. Calling eglReleaseThread separately did not change the exit report. This warrants upstream review. A clean native leak result cannot be claimed.
- Temporary reload deliberately excludes commands, plugins, unresolved expressions, monitor changes and arbitrary Lua. A trial cannot reverse external side effects. Other readers can observe intermediate files during a multi-file transaction. Recovery needs an intact journal and backups.

## Performance against Phase 8.5

These are local medians in milliseconds. Both wheels ran under the same interpreter and dependencies with [tools/benchmark.py](tools/benchmark.py), the same fixture and temporary XDG locations. Each row uses 20 samples except simulation (8). Full analysis includes the index and configuration coverage. The latter now also measures editability and registration evidence. The OS cache was warm. Separate runs on a live laptop cannot resolve small timing differences reliably.

| Workload | 31e6ef8 | Integrated |
| --- | ---: | ---: |
| Help to exit | 95.56 | 99.82 |
| JSON check to exit | 170.87 | 174.36 |
| Text check to exit | 209.80 | 218.89 |
| Textual ready | 546.56 | 562.47 |
| Simulation to exit | 707.00 | 734.37 |
| Lua full | 1.33 | 0.99 |
| Hyprlang full | 1.07 | 0.89 |
| 100 files full | 9.97 | 9.71 |
| 1,000 repeated executable bindings full | 28.27 | 18.83 |
| 10,000 variable declarations full | 99.10 | 103.65 |

The first merged run measured 31.52 ms for bindings and 1.60 ms for Lua. Caching repeated command parsing for one analysis and reusing offline metadata addressed those regressions. A selected command now constructs only its own argument parser. The help path still lists six additional commands. Cold process times increased 2–5% in these runs. Median peak RSS moved from 23.24 to 23.35 MiB for JSON, 58.39 to 58.62 MiB for the TUI and 96.76 to 96.91 MiB for simulation. The [older report](docs/phase-8.5.md) used another baseline and a legacy native binary.

The integrated production tree has 15,107 Python lines, 156 C lines, 73 viewer HTML lines and 61 editor client lines, totaling **15,397 physical lines** including comments and blanks. Packaging scripts, tests, tools, bundled schema data, lockfiles and generated artifacts are excluded.

## Reproduction

Use the commands under [Development](README.md#development). For subprocess coverage, add `patch = subprocess` under `[run]` in a disposable coverage.py configuration, use an absolute source directory for `eidolon`, and combine the parallel data before reporting. Use `--backend nested` when testing GPU behavior. The experimental integrations are ready for manual feature-freeze review. Native exit allocations and remaining coverage gaps should be reviewed before release-candidate signoff.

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
