# Phase 3.6 implementation status

## Interactive terminal

The optional Textual app supports keyboard navigation, slash completion, a bounded transcript and composer, file and diagnostic inspection, local corrections, editor suspension, one-file draft review, isolated previews, settings, optional provider requests and backup recovery. Traditional subcommands keep the existing CLI. Minimal installation does not require the UI dependencies.

- `tui/shell.py` owns layout, input, scrolling, terminal suspension and a serialized background worker. `tui/commands.py` supplies the menu and help registry. `tui/app.py` connects selections to operations.
- `tui/session.py` uses the existing loader, schema, checks, comparator, coverage, proposals and preview backend. `core.commit` is the shared save and dependency verification path. The storage layer also checks the selected backup against reviewed bytes.
- `diagnostics.py` groups compact engine findings without changing JSON results. The observed Lua graph had 23 shortcut warnings, including 10 workspace shortcuts from shared origins, 9 media or brightness shortcuts and 4 other shortcuts. No finding was removed from the count.
- `tui/preferences.py` edits the existing TOML document and keeps acknowledgement hashes in XDG state. AI and preview preferences share the CLI models. The TUI never enables AI automatically.

### Verification and boundaries

The original 235 tests passed on the host before development. The final host run passed all 272 tests, including 37 new ones. Ruff, package builds, pip checks, two minimal installs and a fresh wheel installation with the AI and terminal extras passed. A clean-wheel PTY check verified terminal restoration on Ctrl+D and SIGTERM. The UI suite uses temporary configuration trees, mocked providers, controlled failures and Textual Pilot. A real pseudo-terminal journey on Arch with Hyprland 0.57.2 used a temporary two-file fixture, grouped missing programs, a staged correction, Vim, a genuine isolated before/after comparison, discard, coverage, theme selection and diagnostics. The separate apply, backup and restore tests also use temporary files. [Rendered captures](docs/terminal/) are from Textual with synthetic configuration data.

A PTY measurement from process start through the first home prompt took 0.59 seconds, including terminal emulation. The next three idle seconds used no measurable process CPU time at the resolution of /proc. Filtering the 26-command registry for `cvg` averaged 13 microseconds over 10,000 calls, excluding rendering. These are observations on one host.

The session supports one active draft. A metadata lookup can only explain options present in the attached schema. Natural-language local transformations recognize a small set of numeric visual requests. AI proposals remain limited to allowed Hyprlang visual and monitor literals. External providers were not contacted. Kitty protocol guards and cleanup were tested with mocks. A real Kitty display and additional hardware still need verification. The serialized worker waits for synchronous reads and network timeouts when cancelling. Header detection performs no rendering test and does not cache a successful GPU probe across launches.

Live watching, automatic rollback, LSP support, new adapters and AUR publication remain future work.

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
