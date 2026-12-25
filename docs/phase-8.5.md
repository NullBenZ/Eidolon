# Phase 8.5 measurements

The starting tree was `9495bfc`. Its 295 tests and command inventory differ from the supplied reference. All comparisons use this tree and the same Arch desktop. The CLI, parser and simulation measurements use installed wheels with identical dependencies. The final change to private child frame validation only affects nested capture, measured again after that change.

**Read every four-number cell as minimum / median / p95 / maximum.** Times are milliseconds unless marked. Nearest-rank p95 equals the maximum for small samples. Samples share the OS file cache. These runs do not measure a cold boot.

## Environment and method

Arch Linux x86_64, kernel 7.3.8-arch1-1, Core Ultra 5 225H, powersave governor, CPython 3.14.10. Wayland session on `wayland-1`, Hyprland 0.57.2-4, Hyprlang 0.6.8, Aquamarine 0.16.0, Wayland 1.26.0, protocols 1.50, Mesa 26.3.1, libdrm 2.4.134, libxkbcommon 1.13.3, bubblewrap 0.13.1, grim 1.5, Kitty 0.51.1. One 1920×1200 physical output. Intel i915 exposed one usable render node, `/dev/dri/renderD128`. The restricted shell lacks the desktop sockets and GPU. Separate host runs supplied the real integration evidence.

Run `python tools/benchmark.py` using a standard or dev installation on Linux with Python 3.11+. It uses private XDG paths and the same workloads. For a version comparison use the same driver and fixture with each wheel outside either source tree. For genuine rendering use `python tools/verify-previews.py` and `python tools/verify-live.py --repeat 12` with an installed host. Do not supply a physical desktop configuration to write tests.

## Cold process

20 launches per command, eight for simulation. The driver starts `python -m eidolon.cli` and measures monotonic time to first readable output and successful exit. TUI readiness is the first rendered “Enter Select” prompt in a 110×36 PTY. Peak RSS comes from Linux wait4. Checks use `tests/fixtures/desktop.conf`, no user settings or live IPC. Simulation uses the same 1920×1200 output and `--no-open`.

| Measurement | Baseline | Phase 8.5 |
| --- | --- | --- |
| Help, first output | 298.535 / 305.131 / 313.129 / 317.455 | 68.971 / 81.012 / 86.332 / 86.718 |
| Help, exit | 348.943 / 355.504 / 366.198 / 368.162 | 80.679 / 92.211 / 97.833 / 98.161 |
| Help, peak MiB | 46.02 / 46.25 / 46.367 / 46.5 | 16.652 / 16.652 / 16.652 / 16.652 |
| JSON check, first output | 325.517 / 330.255 / 334.949 / 346.455 | 133.741 / 150.199 / 156.309 / 157.85 |
| JSON check, exit | 402.735 / 432.587 / 445.056 / 455.109 | 148.025 / 169.462 / 175.69 / 179.468 |
| JSON check, peak MiB | 46.449 / 46.664 / 48.582 / 48.613 | 23.012 / 23.238 / 23.363 / 23.434 |
| Text check without color, first output | 321.074 / 332.77 / 340.34 / 343.67 | 170.211 / 175.152 / 184.133 / 186.156 |
| Text check without color, exit | 381.069 / 437.291 / 446.509 / 448.326 | 189.106 / 208.269 / 218.903 / 218.996 |
| Text check without color, peak MiB | 46.59 / 46.812 / 48.602 / 48.707 | 26.043 / 26.18 / 26.285 / 26.309 |
| TUI, first output | 465.637 / 478.161 / 494.398 / 497.809 | 423.922 / 434.639 / 446.834 / 449.595 |
| TUI, ready | 569.349 / 579.815 / 597.707 / 599.797 | 524.762 / 536.972 / 552.954 / 566.832 |
| TUI, peak MiB | 64.93 / 65.135 / 65.34 / 65.355 | 57.148 / 57.42 / 57.586 / 57.816 |
| Simulation, first output | 813.14 / 822.304 / 829.838 / 829.838 | 578.544 / 586.19 / 600.792 / 600.792 |
| Simulation, exit | 996.283 / 1006.672 / 1016.44 / 1016.44 | 696.701 / 702.932 / 720.355 / 720.355 |
| Simulation, peak MiB | 115.707 / 115.791 / 115.828 / 115.828 | 96.441 / 96.555 / 96.797 / 96.797 |

One separate `-X importtime` help trace fell from 377 to 88 timed imports and 324.5 to 79.6 ms summed self time. The help path avoids Pillow, Rich, HTTPX, Tree-sitter, Textual and Pydantic. Python 3.14 argparse still loads its formatter, including _colorize. The gap between median first output and readiness was about 102 ms for Textual in each build. This includes rendering and event dispatch. Import traces and process timings are independent runs.

## Warm configuration work

Each case starts with one uncounted initialization, followed by 20 fresh loads. Load includes source resolution, bytes, hashes and parsing. Full adds schema attachment, checks, compaction, diagnostic index and configuration coverage. First Lua load/full took 7.60/9.77 → 6.81/9.23 ms, first desktop load/full 1.07/2.14 → 0.62/1.65 ms. The include graph has a root and one small variable per file. Binding rows use distinct keys and the same executable. Declaration rows are distinct variables. The real graph run supplied existing schema and monitor data to both versions.

| Measurement | Baseline | Phase 8.5 |
| --- | --- | --- |
| Lua, load | 0.622 / 0.671 / 0.754 / 1.015 | 0.525 / 0.556 / 0.602 / 0.713 |
| Lua, full | 1.49 / 1.7 / 2.105 / 3.243 | 1.277 / 1.345 / 1.421 / 1.607 |
| Hyprlang, load | 0.74 / 0.775 / 0.822 / 0.84 | 0.495 / 0.516 / 0.555 / 0.58 |
| Hyprlang, full | 1.397 / 1.535 / 1.698 / 1.732 | 1.057 / 1.093 / 1.149 / 1.197 |
| 1 file, load | 0.332 / 0.36 / 0.404 / 0.698 | 0.273 / 0.292 / 0.332 / 0.354 |
| 1 file, full | 0.795 / 0.844 / 1.119 / 1.206 | 0.697 / 0.747 / 0.803 / 0.85 |
| 10 files, load | 1.683 / 1.748 / 1.856 / 1.993 | 1.051 / 1.091 / 1.149 / 1.183 |
| 10 files, full | 2.307 / 2.537 / 2.713 / 3.153 | 1.578 / 1.612 / 1.693 / 1.71 |
| 50 files, load | 7.542 / 7.838 / 8.072 / 8.124 | 4.464 / 4.577 / 4.719 / 5.068 |
| 50 files, full | 8.845 / 9.131 / 9.39 / 9.454 | 5.265 / 5.379 / 5.537 / 5.909 |
| 100 files, load | 14.908 / 15.166 / 15.512 / 15.627 | 8.793 / 8.955 / 9.141 / 9.327 |
| 100 files, full | 16.862 / 17.137 / 17.437 / 17.649 | 9.979 / 10.225 / 10.57 / 11.525 |
| 1,000 bindings, load | 25.903 / 26.488 / 28.072 / 42.468 | 12.842 / 12.986 / 13.128 / 13.241 |
| 1,000 bindings, full | 97.005 / 102.261 / 106.081 / 114.569 | 28.227 / 28.494 / 28.834 / 28.9 |
| 10,000 declarations, load | 148.678 / 160.166 / 248.03 / 261.141 | 66.301 / 68.458 / 85.358 / 87.599 |
| 10,000 declarations, full | 231.889 / 248.363 / 340.609 / 342.842 | 96.826 / 100.38 / 119.643 / 124.009 |
| 17 real files, load | 40.215 / 41.151 / 60.558 / 73.354 | 34.132 / 34.651 / 51.733 / 72.559 |
| 17 real files, full | 49.703 / 51.179 / 74.88 / 91.77 | 39.927 / 40.465 / 61.253 / 84.842 |

The process high-water mark after 100 files was 51.1 → 40.0 MiB, after bindings 63.9 → 41.6 and after declarations 130.1 → 52.4. These are cumulative within each run. The measured include range scales roughly linearly. The hot path no longer constructs a Pydantic model per internal directive or searches PATH per repeated executable. Monitor corrections index configured names instead of scanning every output per candidate. File revalidation stays independent of the analysis caches.

## Preview

Pillow stage samples use one warm-up and 20 iterations. The same decoded image occupies both sides for comparison composition. First wallpaper generation was about 38 ms in each build. Peak RSS in this separate process fell from 114.8 to 89.5 MiB.

| Measurement | Baseline | Phase 8.5 |
| --- | --- | --- |
| Scene drawing | 418.559 / 419.722 / 423.121 / 425.507 | 239.029 / 240.543 / 241.461 / 242.062 |
| PNG write | 120.564 / 121.106 / 122.609 / 122.705 | 67.307 / 68.25 / 68.786 / 69.133 |
| Comparison canvas | 8.675 / 9.327 / 9.679 / 9.789 | 7.24 / 7.878 / 8.342 / 8.482 |

Fitting wallpaper once, bounding shadow work and avoiding a redundant one-output canvas preserved all pixels across 30 size, layout, shadow, scale and gap combinations. PNG compression level 1 trades space for speed. The CLI sample grew from 294,964 to 379,957 bytes with identical decoded pixels and metadata.

Three cold native starts at 1280×800 and 20 changed saves on one persistent scene used the same **legacy prebuilt host** and no viewer. Wall times come from monotonic markers in a disposable supervisor copy. Initialization boundaries include readiness checks. Cleanup includes the restart exercise on the last run. Warm time starts at notification and includes debounce. RSS sums the driver and descendants sampled every 50 ms, so it double-counts shared pages and can miss spikes.

| Measurement | Baseline | Phase 8.5 |
| --- | --- | --- |
| Prepare scene inputs | 65.8 / 73.6 / 76.6 / 76.6 | 42.4 / 54.7 / 63.9 / 63.9 |
| Launch to host spawn | 68.3 / 71.4 / 74.4 / 74.4 | 68.4 / 68.7 / 69.6 / 69.6 |
| Host to Hyprland spawn | 121.4 / 121.6 / 121.7 / 121.7 | 121.5 / 121.5 / 121.8 / 121.8 |
| Hyprland to sample client launch | 782.6 / 792.4 / 820.9 / 820.9 | 757.5 / 794.0 / 803.0 / 803.0 |
| Create and map sample windows | 874.1 / 880.8 / 887.7 / 887.7 | 831.0 / 854.9 / 856.6 / 856.6 |
| Cold update to first PNG | 2146.643 / 2163.192 / 2243.069 / 2243.069 | 2048.848 / 2112.602 / 2157.21 / 2157.21 |
| Cleanup | 17.7 / 18.2 / 33.3 / 33.3 | 33.1 / 33.6 / 37.9 / 37.9 |
| Process group peak MiB | 584.648 / 587.883 / 598.828 / 598.828 | 572.07 / 573.113 / 586.406 / 586.406 |
| Warm debounce | 130.293 / 130.428 / 130.671 / 130.795 | 130.223 / 130.434 / 131.009 / 131.166 |
| Warm parse | 0.835 / 1.273 / 1.878 / 1.921 | 0.662 / 1.006 / 1.692 / 2.058 |
| Validation | 0.267 / 0.352 / 0.55 / 0.564 | 0.161 / 0.237 / 0.292 / 0.354 |
| Visual state | 0.076 / 0.117 / 0.151 / 0.186 | 0.072 / 0.107 / 0.133 / 0.219 |
| Verified reload IPC | 1.633 / 1.941 / 2.159 / 2.911 | 1.4 / 1.848 / 2.449 / 2.521 |
| Stabilization | 72.64 / 73.429 / 74.676 / 74.964 | 70.753 / 72.947 / 74.669 / 76.784 |
| grim capture and encoding | 70.572 / 75.75 / 83.361 / 83.622 | 55.374 / 73.495 / 77.857 / 80.212 |
| Warm notification to PNG | 280.209 / 287.279 / 293.272 / 294.199 | 266.239 / 283.941 / 288.773 / 290.289 |

Native cold medians varied from 2.11 to 2.26 s across updated runs. Small differences between builds do not demonstrate a native speedup. A separate 20-save GTK run recorded 15.72 / 16.72 / 25.79 / 26.10 ms from publication to decode and 40.94 / 55.59 / 70.95 / 79.97 ms from publication to paint. Physical scanout was outside the measurement. Nine genuine 1920×1200 comparison pairs took 4.98 / 5.22 / 5.59 / 5.59 seconds. The independent live verifier produced 26 frames in one child with a 320 ms median and 334 ms p95 across 22 saves.

## Retention and ownership

Tracemalloc ran in one process with a mocked monitor query. After five warm-ups, each row shows the change in traced KiB after collection and the observed descriptor count before and after. Linux RSS includes allocator arenas and non-Python libraries.

| Loop | Baseline Δ KiB | Phase 8.5 Δ KiB | FDs in both builds |
| --- | ---: | ---: | --- |
| 100 Lua analyses | 0 | +1 | 4 → 4 |
| 100 workspace opens and closes | +10 | 0 | 4 → 4 |
| 100 draft adjustments | +26 | +17 | 4 → 4 |
| 10 forced simulated live updates | +1 | +1 | 6 → 6 |
| 100 TUI navigation events | +39 | +39 | 7 → 7 |

Both builds returned to four descriptors and one thread after teardown. Navigation held 16 tasks. Repeated scene RSS plateaued higher, about 89 vs 80 MiB in this mixed process, even though one-shot peak memory fell. For 10,000 declarations, retained Python allocations fell from 30,488 to 9,940 KiB and trace peak from 34.55 to 11.36 MB. The baseline's largest site was Pydantic construction at 22.6 MiB. This justified slotted records. The test cannot rule out slower growth or native leaks.

One PTY sample per build showed idle RSS 65.3 → 57.4 MiB. Three seconds idle used zero and one 10 ms CPU ticks. A previous run reversed those counts. Both are near the sampling floor.

## Source review and coverage

[Module metrics and responsibilities](../LEARNING_MAP.md) cover every production module. Ruff C901 at threshold zero measured Python McCabe complexity. AST traversal counted function definitions, import targets and control depth (elif chains count once). No exact repeated function body of five or more lines or consecutive four-statement block spanning six or more lines was found in either tree. This comparison retains identifiers and misses semantic duplication. No separate cognitive-complexity tool was available.

- Shared review, schema inheritance, binding interpretation, monitor conversion and publication checks remove parallel logic. Command routing and terminal interaction remain separate. Their cancellation and presentation rules differ.
- Maximum complexity fell from 37 to 32, mean from 4.52 to 4.42 and deepest control nesting from 7 to 6. Functions above 10 rose from 49 to 51. Both versions have 17 above 20. Examples include fix alternatives (37 → 28), preview display (34 → 24), live event loop (33 → 27) and keyboard handling (33 → 29).
- The largest module remains the 1,004-line TUI workflow. The next difficult parts are setting validation and the partial Lua interpreter. Splitting every rule, introducing generic dispatch frameworks or caching mutable include graphs would complicate review. Stronger invalidation proof would be needed before sharing parsed state across revisions.
- The safety review covered input limits, symlinks, private staging, failure after partial rename, wrong inode and changed backups, peer credentials, sandbox mounts, HTML escaping, control characters, credential redaction and optional imports. These are scoped checks. No network provider or physical desktop rollback was exercised.

Coverage.py and mypy were absent from the available offline environments. For both host suites, CPython 3.14 sys.monitoring LINE events were intersected with unique AST statement starting lines excluding constant expressions. BRANCH_LEFT and BRANCH_RIGHT events were matched by code location and instruction offset against both outcomes of POP_JUMP and FOR_ITER instructions, including nested code objects. The denominator includes every production Python file. Separate child interpreters contribute no hits. This is an estimate with a different branch definition from coverage.py.

| Instrumented Python | Baseline | Phase 8.5 |
| --- | ---: | ---: |
| Statement lines | 5,442 / 7,045 (77.25%) | 5,611 / 7,156 (78.41%) |
| Branch outcomes | 4,351 / 7,204 (60.40%) | 4,433 / 7,250 (61.14%) |
| Combined | 68.73% | 69.72% |
| Storage statement lines | 90.95% | 94.49% |
| Storage branch outcomes | 58.62% | 65.24% |

The 85% target remains open. High-value gaps include native installer failures, supervisor paths, editor interactions and recovery during filesystem failure. The GPU runs are separate evidence. The in-app `coverage` command measures recognized configuration constructs.

## Dependencies

All counts exclude Eidolon and pip. No runtime dependency was added or removed. The optional extras also installed independently from local wheels.

| Role | Direct distributions | Transitive distributions in this environment |
| --- | --- | --- |
| Core | Pydantic 2.14.0, Rich 15.0.0, Pillow 13.0.0, tree-sitter 0.27.0, tree-sitter-lua 0.5.0 | annotated-types, pydantic-core, typing-inspection, typing-extensions, markdown-it-py, mdurl, Pygments |
| Optional AI | httpx | anyio, certifi, h11, httpcore, idna |
| Optional terminal | textual, tomlkit | linkify-it-py, mdit-py-plugins, platformdirs |
| Development and packaging, in addition to both extras | pytest, ruff, build, setuptools, wheel | iniconfig, packaging, pluggy, pyproject-hooks |

Pydantic handles external data, Rich handles CLI formatting, Pillow draws and verifies frames, and the two Tree-sitter packages supply the Lua parser and grammar. Python 3.10 additionally needs tomli. Later versions use tomllib for reading. Tomlkit preserves formatting during edits. HTTPX loads when requested. No separate AI SDK is required. The native path additionally uses system tools, GTK bindings and a wlroots host. No LSP extra exists.
