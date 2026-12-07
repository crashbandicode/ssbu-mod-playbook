# Completion checklist

2026-10-31. What an agent proves before it says a plugin task is done. Each
item is tagged **M** (mandatory for every plugin), **C** (conditional: the
condition is stated, and when it does not apply the report says N/A and
why) or **E** (an example of how it was done, not a rule).

```text
python3 -I tools/check/compliance.py <plugin repo> [--nro <file>] [--base <ref>] [--trace <design.md>]... [--out report.md]
```

Pass `--base` (the commit the branch started from) and `--trace` (the design report) for every branch: without them
the two rows below stay `agent` rows, and a brief can require them.

fills the rows a machine can verify and prints the report. The agent
completes the rest with evidence: a file, a log line, a command's output. A
row without evidence is not a pass. Keep the finished report with the
evidence doc.

Run it once per phase or release candidate, over all of that phase's Eden
runs, not after every run. A single run only writes its short `RESULTS.md`
([MACROS](MACROS.md), "Test runs", rule 9).

## Implementation

- **M** `crate-type = ["cdylib"]` only. An `rlib` alongside makes Cargo skip
  LTO for the crate without saying so, and its code stays in the resident
  image the game's heap pays for. Shaderdb-probe went from 1,081,344 to
  618,496 bytes resident with the same exports. Evidence: `Cargo.toml` and
  `tools/build/nro_size.py` on the shipped NRO.
- **M** Release profile `opt-level = "s"`, `lto = true`,
  `codegen-units = 1`, `panic = "abort"`; `skyline = "=0.6.0"`; toolchain
  `1.98.1`.
  - The checker reads operator approvals from the playbook's
    [acceptance registry](../tools/check/accepted.toml), keyed by the Cargo
    package and restricted to its recorded repository. For the exact
    approved profile it reports the date and verbatim quote. The only other
    row with a registry approval is the site-guard size below.
  - `opt-level = "z"` instead of `"s"` only when measured, all four recorded (an agent row in the report): the
    resident before and after; the stack analysis on the `"z"` ELF, which reads prologues LLVM's machine outliner
    split into `OUTLINED_FUNCTION_*`; the svc-clobber check on it, following those bodies (an outlined body may read
    the caller's x8–x17); and a timed Eden run of the plugin's frame-precise rows. TrainingRooms rc.8 R6
    (2026-11-11): −741,376 B resident; its poll path grew 145,504 → 177,184 B.
- **M** Pure logic in `model.rs` with host tests; `runtime.rs` only under
  `#[cfg(target_os = "switch")]`.
- **M** Gates pass, one cargo call each: `cargo test`,
  `cargo clippy --all-targets -- -D warnings`,
  `cargo build --no-default-features`, `cargo skyline build --release`, and
  the diag build on its own. Evidence: the outputs.
- **M** No heap in hooks: a counting allocator and `heap_allocations=0` in
  the install line.
- **M** Fixed buffers, a writer thread on a static stack, files opened from
  stack-built paths. **E** gsp-visualizer, ssbu-gnw-judge-log.
- **M** Every fix solves the root cause. Otherwise the workaround (guard,
  skip, restriction, tolerance, lint `allow`, feature gate, setting off) went
  to the operator with its root cause, cost and a recommendation, and was
  approved before it shipped. The report lists each approved workaround with
  its date ([WORKFLOW](WORKFLOW.md), "Root cause, or the operator's
  approval"). Defects that share one cause were checked for a single
  abstraction, and the report says which approach was chosen and why.
- **M** Every user-facing refusal the branch adds cites an approved restriction (operator 2026-11-05, after a worker
  shipped "Turn Player Swapping on to switch Player 1" without asking). A refusal is a string literal that refuses or
  restricts what the user asked for ("Turn X on to …", "unavailable", "not available", "only when", "requires",
  "cannot", …). The line, or one of the 3 above it, carries `// restriction: <ID>`, and `docs/RESTRICTIONS.md` has a
  table row `| <ID> | message | why | approved |` whose last cell records the operator's approval (a date or decision
  ID; `pending` does not count). An ordinary refusal ("busy", "a save state is loading") is listed once like any other.
  Evidence: `compliance.py --base <branch start>`.
- **M** The design report, written before the code, has a requirement-trace table: one row per clause of the
  operator's request, quoted verbatim, the design element that implements it, and the test(s) that prove it, as
  backticked function names (`| Operator clause | Design | Test |`). A requirement "the same as X" is proven by a
  parity test that runs X and the new path through one table of cases. Every row names a test and every named test
  exists. The design report is a working file beside the handoff. Commit
  any external verification needed for a reproducible check as verification
  evidence, separate from the player docs. For an external test, add
  `Repository`, `Commit` and `Receipt` columns with the owner/repository, full
  commit SHA, and a relative link to a regular file tracked in the repository
  being checked. Use the real file path. Absolute paths and symbolic links
  fail this check. The receipt must identify that repository and commit in
  `Repository:` and `Commit:` lines and list each named test with its result
  in a `Test | Result` table outside examples. Only an exact `PASS` counts.
  The checker reads the committed receipt without making a network request.
  Evidence: `compliance.py --trace <design report>`.

## Hook safety

- **M** Version guard: the game reads `13.0.5` or nothing is installed and
  the log says `result=unsupported_version`. The machine row uses a source
  heuristic for the Skyline startup path. Review the code to confirm that
  the gate compares the version returned by the game and that rejection
  precedes every installer. Import aliases and function pointers can hide
  calls, and a getter can return a constant after querying the game.
- **M** 64-byte guard on every hooked site, every called function and every
  relied-on instruction; a mismatch leaves that site alone and the log names
  it. A site-specific operator approval in the playbook's acceptance registry
  gives the source path, declaration name and exact width. The checker still
  checks the usual inline guards. A recorded site that disappears or changes
  width fails.
- **M** Card scan before the site is chosen: `tools/build/scan-offsets.py`
  over the card copy, for the site and, for a virtual function, its vtable
  slot. Evidence: the scan's output and the copy's date.
- **C** (another plugin hooks or may hook the site) Sharing v1 or the chain
  rules ([HOOK-SHARING](HOOK-SHARING.md)); the owner election runs before
  the byte guard; both stand-in modes (`foreign=inline`, `foreign=far`) and
  both load orders tested in Eden. N/A only when the scan showed nobody at
  the site, with the scan cited.
- **M** Hook after the prologue, or call the game function instead of
  hooking it; hook the most specific instruction.
- **M** No game hook blocks on a lock a plugin thread can hold: the hook
  `try_lock`s or reads a published value ([WORKFLOW](WORKFLOW.md), "Hooks
  never wait on a plugin thread"). Evidence: a lock-reach test, like
  TrainingRoomsForUltimate's `tests/hook_locks.rs`/`tests/lock_order.rs`,
  passing on the branch and failing on a seeded violation; or the
  recorded reason none applies (no plugin threads, or no locks). Every
  hook counts as exposed; only one a trace shows on MainThread alone may
  be excepted, by name, with the run label and hit counts (never reached:
  still exposed).
- **M** No diag code or strings in the shipped NRO (`diag` feature off; no
  `diag.txt` or `standin` strings). Evidence: `compliance.py`.
- **M** The shipped NRO writes its install line and nothing per frame.
  **C** (a logging plugin whose product is the log) its data files too, but
  no per-frame diagnostics.

## Online (C: the plugin runs during online play)

- **C** Read-only rules reviewed in the code, hook by hook: no checked random
  number drawn, no native code that draws one skipped or reordered, no
  simulated state written (ssbu-desync-detector `docs/WHAT-IS-CHECKED.md`).
  Evidence: the review in the evidence doc.
- **C** Replay A/B with the desync detector: the same replay with and
  without the plugin, identical check values and positions.
- **C** Online-only paths: two consoles, the detector on both, the changed
  path played to its end so the session after it is checked;
  `desync_seen=0` at the same `frame=` on both.
- **E** ssbu-gnw-judge-log: four replay A/Bs, including a replay without
  the plugin's fighter that produced only the install line.

## Eden

- **M** Claim written before `Up` and released after `Down`, also after a
  failed run. Evidence: the coordination file's lines.
- **M** At most two Eden instances on every host (operator 2026-11-04, XPS 2026-11-06; the Ally's second slot is a
  2026-11-28 proposal and a pair has not run there; the lifecycle enforces it), MemAvailable at least 10 GiB for the first instance and 9 GiB for a second one (operator 2026-11-04), never profile `a`,
  display `:61` or another agent's runs.
- **M** The lifecycle boots every XPS Eden at 0.5x (`core.resolution_setup` = 1 before `game.load`; operator 2026-11-06:
  "yes, make half res the XPS default"). Thermald stays on. Timed rows run only on the Yoga, the Ally or the XPS
  (operator 2026-11-10; [WORKFLOW](WORKFLOW.md) rule 8). At load, thermald
  `--adaptive` cuts PL1 to 15 W; 29.5 W is the idle value. `xps-dual-03` ran a median of 59.3 simulated frames/s with
  thermald on; `xps-dual-04` ran about 60 with thermald off, at 100 °C. An `eden_settings` value on the run or the
  instance overrides the default, and the instance wins ([EDEN](EDEN.md)).
- **M** The profile is a copy with the game content hard-linked (`gv.py
  prep`, or `cp -al`); a full copy per profile fills the filesystem. Only
  the copy is changed. Byte-identical files are links, and files that differ
  or that the run writes in place (saves, rewritten INI/config, shader
  caches, logs) are real copies ([EDEN](EDEN.md), "Link what is identical,
  copy what is not"). Evidence: `du -sh` against `du -sh --apparent-size`
  on the copy.
- **M** One `CARGO_TARGET_DIR` per source copy, never shared between copies
  of the same workspace, and the cargo home shared per host and toolchain;
  sources refreshed with new file times; `df -h /` checked before every build or Eden
  launch, stopping below 40 GB free (60 GB before an Eden `Up`); finished work's build products deleted,
  with a manifest, while NROs, receipts and logs are kept ([WORKFLOW](WORKFLOW.md),
  "Build caches and disk").
- **M** Every wait gated on a log line or a screenshot check, between macro
  segments too ([MACROS](MACROS.md), "Hybrid"); a fixed sleep only where
  neither exists, and then rounded up.
- **M** A test run plays `tools/eden-runner/runner.py` with the run's own
  `rows.json`, extended by project step hooks (`eden/steps.py`) where the
  plugin needs them; no copied or forked runner. It was written and had an offline
  dry run before `Up`: recorded segments with sha256, automated gates, a receipt per
  row, rows chained on their end state, and the full restore once at `Down`
  ([MACROS](MACROS.md), "Test runs: the runner is ready before Up"). Manual
  input only to build a missing segment, which is then recorded into the
  runner. If no row is done 15 minutes after the first settled screen, stop
  and fix the runner. Up within 15 minutes of the order (30 when segments
  must be recorded), with the rows that pass; no extra offline suites before
  boot. At `Down`, segments, runner and row list committed to `eden/`.
  Evidence: the runner's path and dry-run log, the order and `Up` times, and
  the `macro.play` calls in `control.jsonl`.
- **M** Eden rows use the shared ROUTES blocks; hand-built boot routes need a reason ([ROUTES](ROUTES.md)).
  Evidence: the `routes:` steps in `rows.json`, or the reason written beside a hand-built route.
- **M** Starting states come from a fixture, a segment, a hook or one bounded
  recording, named in `rows.json` `"setup"` before `Up` (`eden_test.py up`
  refuses without it); `eden_test.py pace` stayed under budget (40
  hand-driven inputs, 15 minutes without a newly passed row) or the boot was
  stopped and the rows fixed ([MACROS](MACROS.md), rule 13). Evidence: the
  `setup` list and the `pace:` lines in the run's output.
- **C** (a row depends on a mod in `ultimate/mods`: stage, fighter, UI or
  sound replacement) the card's `libarcropolis.nro` is in the run's pinned
  plugins. The lifecycle moves every unpinned NRO aside, so without it no mod
  loads and the row shows stock assets ([EDEN](EDEN.md), "Mods need
  ARCropolis"). Evidence: the pin in `config.json`, and the game's own screen
  showing the mod in the same boot (for a stage, the native stage select).
- **M** A run whose precondition line never comes is aborted and retried
  under the next label ([EDEN](EDEN.md), "Queue runs").
- **M** Game-side facts are captured with guest tracing on a run already
  happening: persistent `trace.*` points (from boot via the lifecycle's
  `trace`, or armed during the run) on builds that have them, the one-shot
  tracepoint otherwise ([EDEN](EDEN.md), "Instrument the running game
  without rebuilding"). A diag rebuild or an extra trace boot only for what
  tracing can't see (allocation accounting, watchpoints), with the reason in
  the handoff. Evidence: the trace JSONL or captured result, and the build
  it ran on.
- **M** The ruleset is the shortest that covers the path under test: 1
  stock, a 1:00 limit, items, hazards and FS meter off ([EDEN](EDEN.md),
  "Keep matches short"). A longer match only when the test needs it, with
  the reason in the handoff. Evidence: the ruleset screenshot or the match
  length in the log.
- **M** Profile restored after the run: set-aside NROs back, saves and
  replays back, temp files removed, the host released.
- **M** The run's copies pruned at `Down`: the files the run wrote copied to `out/post-run-<key>/` first, then
  `work/`, `state/snapshot-*` and `state/post-run-*` deleted (`--keep-state` only when asked), and `Up` refused below
  60 GB free (`disk_floor_bytes`) ([EDEN](EDEN.md), "Down"). Evidence: RESULTS.md's `Prune:` line.
- **M** The run's stage copy and bound raw recordings removed at `Down`, and nothing another run may need: every
  path `eden_test.py down` kept is in `out/down-cleanup.json` with its reason, and was either cleared later or is
  still needed ([EDEN](EDEN.md), "Down"). Evidence: RESULTS.md's `Cleanup:` line.
- **M** `console.log` searched for `panic`, `abort`, `crash` and `Unmapped`;
  an `Unmapped Read`/`Unmapped Write` below `0x1000` or inside the plugin's
  activity window fails the lane, because Eden tolerates the null read the
  console faults on ([EDEN](EDEN.md), "Read the results"). A clean scan
  doesn't prove there was no null read (Eden misses some; lr-14t): every
  native return or game-memory value used as a pointer has its type checked
  against the game's bytes. `run.json` and `memory.peak` kept with the run.
- **M** Every local command under the memory and time guard; anything with
  `${var}` in a script file.
- **M** Each run's outputs kept under its label.

## Physical console

- **C** (a physical Switch run is in scope) The operator confirms one rig owner
  and the authorized card scope before live input. Keep the claim through
  checkout, including a failed or interrupted run. The user handles physical
  connection and disconnection. DBI exposure follows the current session grant. [Console testing](CONSOLE-TESTING.md)
- **C** (a console session is authorized) Confirm operator-exposed DBI at install and checkout, or record the operator, time, exact words and session output for this run’s DBI pad grant. Check the dry-run custody mode. Retain the shared row packet, exact
  release and lineup pins, fixture hashes, private navigation reference hashes
  and dry-run result from its own output directory. Validate the new shared
  procedures on Eden separately. Bind the pad mode, actual capture,
  fresh default-Off install, deliberate activation and native provider reads
  to the same physical boot. Leave any inherited bridge backup untouched.
- **C** (a console session reaches rows) Use bridge-first gates with current
  boot, generation and complete native replies. Keep dispatch, observed effect
  and human visual grades distinct. Record the exact known dialog, authorized
  row context and confirmed resume gate. For an unexpected dialog, stop input
  and retain the untouched screen and evidence for operator handback. Continue independent rows when their setup
  remains qualified.
- **C** (a console row makes a picture or timing claim) Verify ownership of the OBS recording and its configured capture source. On Linux use the owned OBS user unit with CPUWeight=10000. On Windows verify the configured idle OBS process before starting the session recording. Retain the original, row
  interval, boundary counters, one-second OBS samples, decoded samples and
  SHA-256. Stop below 60 GB free on the actual recording volume. Report
  measured one-second losses over five frames and have a reader document the
  visible result. Use fenced native game evidence
  for simulation timing. Book measured rig, capture and review durations
  with overlaps named. Mark estimates and any unmeasured intervals.
- **C** (an authorized console session alters card files or stages a bridge)
  Journal each SD-only operation, maintain independent originals and a
  run-owned ledger, then verify restored hashes and original directory names
  with fresh readback after normal close. Reopen only the verified original
  claim for an interrupted checkout. Release only after verified checkout of
  the card, final HOME, neutral pad and stopped owned capture unit.

## Evidence and docs

- **M** The README has one paragraph, a captioned full-screen demo (a
  resolving demo video or a committed preview image), the install path,
  the build commands, a license line and the AI-assistance disclaimer.
  Give the date and build in the caption. Docs and tutorial clips are MP4,
  legible and show the effect. Each `<video>` must resolve: use this
  repository's forge media blob URL of the committed clip and add a relative
  "Open the clip" link; Forgejo does not play a relative `src`. Keep
  `autoplay`, `muted`, `loop`, `playsinline` and `controls`; `controls` lets
  a viewer press play when autoplay is blocked. Missing attributes are
  notes. Guidance, reported as notes rather than failures: H.264 `yuv420p`,
  main clips about 1280×720 from 1080p, close-ups (`-zoom.mp4`) at the size
  that makes the detail readable, source frame rate, CRF 23–24, `slow`,
  `+faststart`, no audio and about 10 s at most; see [GIFS](GIFS.md).
  Use GIF only where an image is required. Keep README GIF previews 1280
  pixels wide and under 10 s, with at least 12 fps for gameplay and 10 fps
  for menus, or the actual source rate if lower. Never use keyframe-only
  clips. For test evidence, keep the 1080p clip and a 2–3× zoom crop ([GIFS](GIFS.md)).
- **M** A dated evidence doc: run labels, the build (commit or NRO sha256),
  what was done, what the log showed. For Eden test runs, each run's short
  `RESULTS.md` plus the runner receipts are that doc; the phase's
  compliance report collects them.
- **M** Eden rows are grouped into as few boots as the hosts and builds allow:
  one `rows.json` per boot covering every reachable open row. A failed row
  is fixed or deferred and the same boot carries on ([MACROS](MACROS.md),
  "Test runs", rule 8). Evidence: the run labels against the row list.
- **M** Test runs continue past a failing row and the batch is fixed in one
  go. The operator, 2026-11-06: "it should also not stop at the first bug if
  possible but test everything it can and fix it all in one go to avoid one
  bug fix, reboot, another, reboot etc". Evidence: `out/summary.json`.
- **C** (the evidence cites numbers computed from logs) every such number
  comes from a committed script over the logged files, with host tests, and
  the command is named next to the numbers.
- **M** No operator quotes, no claims beyond the tests.
- **C** (the evidence says a particular picture, icon or mod asset is shown)
  the frame is put next to the expected image decoded from its source file
  (the mod's file, or the stock file from `data.arc`), and the stock case is
  ruled out the same way ([GIFS](GIFS.md), "Check before you use it").
  Evidence: the side-by-side image and the decoded files' paths.
- **C** (the change alters something a recorded decision covers) the commit
  and report cite the decision (document, item, date) and, when a newer
  order reverses it, say so plainly; the new decision is recorded where the
  old one lives ([WORKFLOW](WORKFLOW.md), "Design changes and recorded
  decisions").
- **M** The handoff file current at each checkpoint: branch, commit,
  evidence, live state, next commands; no secrets. A handoff is a working
  file and is never committed (operator, 2026-12-06). Keep `HANDOFF.md` in
  the plugin's working tree with `*HANDOFF*.md`, `*handoff.md` and
  `HANDOFF*.json` in `.gitignore`, or declare an external location in
  `AGENTS.md`, for example `External handoff: ../evidence/HANDOFF.md`.
  The checker prints the location and fails when a handoff note is tracked.

## Release and card (C: the operator ordered it)

- **C** Minor version bumped, annotated tag, Forgejo release with the NRO,
  `manifest.json` and `SHA256SUMS.txt`; every asset verified by anonymous
  download.
- **C** A rebuild of the tagged commit is byte-identical to the released
  NRO.
- **C** Install over DBI MTP (or the mounted card with `upgrade2-ums.py`; a swap of one plugin for another with `swap-ums.py`; Skyline's `exefs/subsdk9` with `replace-exefs.py`): preflight (card listing, local copies, `old`
  sha256 matches), a rollback copy on the card, readback of the new NRO,
  every other plugin and the protected files; receipts kept; a phase with an
  existing receipt is not re-run.
- **M** The user connects and disconnects the Switch. The agent never
  mounted, unmounted, ejected or remounted the card and never started or
  stopped DBI or hekate UMS; it read and wrote the SD only through what the
  user exposed (MTP, or the mount point), and its report told the user when
  the card could be disconnected. `compliance.py` fails scripts that carry a
  mount, unmount, eject or power-off command.
- **M** Without the order: nothing pushed, tagged or written to the card,
  and the report says so.

## Git and routing

- **M** Forgejo, never GitHub; push only on the operator's order; commit
  messages from a UTF-8 file.
- **M** The model and effort gate and the per-thread watcher follow the
  routing authority (`/home/intpa/.codex/DELEGATION_ROUTING.md`); they are
  not restated here.
- **M** Every spawned worker read this playbook itself before changing code
  ([DIGEST](DIGEST.md) completely, then in full each section it lists for the
  work, and further sections when the work reached them), built its own
  checklist and ran `tools/check/compliance.py` before READY; the brief that
  spawned it gave that read order and recorded the playbook commit it
  followed.
- **C** (several workers or Eden hosts) one persistent worker per host
  carries follow-ups in its own session. Every brief ends in a done-checklist:
  PASS, FAIL or BLOCKED with a reason. Working routes, chords and fixtures go
  into the shared route library when they first work. The coordinator enforces
  the Up deadline and watches for stalls ([WORKFLOW](WORKFLOW.md), "Running
  agent workers without churn"). Evidence: the session list against the
  hosts, and the library's commits.

## The report

One table, `Requirement | Tag | Result | Evidence`, with Result one of
`pass`, `fail`, `N/A: <reason>` or `not authorized`. `compliance.py` prints
it with the machine rows filled and the others marked `agent`; replace
every `agent` before declaring completion, and list the failed, skipped and
unverified rows in the final message.
