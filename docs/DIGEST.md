# Playbook digest

2026-12-07. A map of this playbook for agents doing Skyline plugin work. Part A
states the rules that always apply, each with a pointer
`(file, "Section heading")` to where it is written in full. Part B lists which
sections to read in full for each kind of work. Part C is the procedure before
you say done.

Read in this order:

1. Pull the clone (`git -C ~/ssbu-mod-playbook pull --ff-only`) and record its
   commit (`git -C ~/ssbu-mod-playbook rev-parse --short HEAD`) in the project's handoff.
2. Read this digest completely.
3. Read in full each section Part B lists for the work at hand.
4. Open further sections when the work reaches them.
5. Build the task's checklist from `docs/CHECKLIST.md`.
6. Run `tools/check/compliance.py` before you say done.

## Part A: rules that always apply

### Reading, briefs and routing

- The read is per agent, not per project: a primary that has read this
  playbook does not cover the workers it spawns. Every brief that spawns a
  worker on a plugin gives it the read order above, names the clone path and
  records the playbook commit it followed (README.md, "Delegated workers read it too").
- A worker that cannot read the playbook stops and says so instead of working
  from the brief alone (README.md, "Delegated workers read it too").
- Every spawned worker builds its own checklist and runs
  `tools/check/compliance.py` before READY (docs/CHECKLIST.md, "Git and routing").
- The model and effort gate and the per-thread watcher follow the routing
  authority (`/home/intpa/.codex/DELEGATION_ROUTING.md`); the playbook does
  not restate them (docs/CHECKLIST.md, "Git and routing").
- A log line you assert must exist in the source: grep the plugin's source for
  its format string before a row waits on it, and check that the code path
  really emits it (docs/HARNESS-LESSONS.md, "Verify, don't recall").

### Plugin layout and build

- `crate-type = ["cdylib"]` only. An `rlib` alongside turns LTO off and leaves
  code in the resident image the game pays for (README.md, "Rules that bite")
  (docs/CHECKLIST.md, "Implementation").
- Use `opt-level = "s"`, `lto = true`, `codegen-units = 1`, `panic = "abort"`,
  `skyline = "=0.6.0"` and toolchain `1.98.1`. Using `"z"` requires all four recorded checks;
  the checker recognizes registry approvals only for the recorded package, repo and exact profile
  (docs/CHECKLIST.md, "Implementation").
- Pure logic in `model.rs` with host tests; `runtime.rs` only under
  `#[cfg(target_os = "switch")]` (docs/CHECKLIST.md, "Implementation")
  (docs/WORKFLOW.md, "1. Start from a working plugin").
- Run one Cargo call per gate: `cargo test`, `cargo clippy --all-targets -- -D warnings`,
  `cargo build --no-default-features`, `cargo skyline build --release`, then the separate diag build.
  Set `CARGO_TERM_COLOR=never` and `CARGO_TERM_HYPERLINKS=false`; on Eden hosts use `nice -n 19`
  and `CARGO_BUILD_JOBS=2` (docs/CHECKLIST.md, "Implementation") (docs/WORKFLOW.md, "4. Gates").
- No heap in hooks: a counting allocator and `heap_allocations=0` in the
  install line (docs/CHECKLIST.md, "Implementation").
- Fixed buffers, a writer thread on a static stack, files opened from
  stack-built paths (docs/CHECKLIST.md, "Implementation").
- At boot, write one install line to `sd:/ultimate/<plugin>/events.log` and the Skyline log.
  The shipped NRO writes nothing per frame; keep per-event diagnostics in `diag`. A logging
  plugin may ship its product data files, but no per-frame diagnostics
  (docs/CHECKLIST.md, "Hook safety") (docs/WORKFLOW.md, "3. Log what happened").
- No diag code or strings in the shipped NRO (`diag` feature off; no
  `diag.txt` or `standin` strings) (docs/CHECKLIST.md, "Hook safety").

### Hooks and guards

- Version guard: the game reads `13.0.5` or nothing is installed and the log
  says `result=unsupported_version`; review that the gate compares the version
  the game returns and runs before every installer (docs/CHECKLIST.md, "Hook safety").
- Guard every hooked site, called function and relied-on instruction with 64 bytes, except for a
  site-specific width approved at its registered path and declaration. Handle recognized foreign hooks
  under the sharing rules; leave any other mismatched site alone and log its name
  (docs/CHECKLIST.md, "Hook safety") (docs/WORKFLOW.md, "2. Guard, then hook").
- Scan the card before choosing a site: `tools/build/scan-offsets.py` over
  the card copy, for the site and, for a virtual function, its vtable slot
  (docs/CHECKLIST.md, "Hook safety").
- When another plugin hooks or may hook the site, elect the owner before the byte guard,
  follow the sharing or chain rules and test both stand-in modes and load orders in Eden.
  Claim N/A only with a cited scan showing nobody at that site (docs/CHECKLIST.md, "Hook safety").
- Hook after the prologue, or call the game function instead of hooking it;
  hook the most specific instruction (docs/CHECKLIST.md, "Hook safety").
- A game hook uses `try_lock` or a published value for locks a plugin thread can hold;
  the plugin side never waits for the game. Prove lock reach with a passing test that fails on a seeded
  violation, or record why none applies (docs/WORKFLOW.md, "Hooks never wait on a plugin thread")
  (docs/CHECKLIST.md, "Hook safety").
- Treat every hook as exposed unless a trace shows it only on MainThread. Name exceptions with run
  labels and hit counts (docs/CHECKLIST.md, "Hook safety").

### Fixes, refusals and design

- Fix the root cause or get operator approval before shipping a workaround (guard, skip,
  restriction, tolerance, lint `allow`, feature gate, setting off). Give the known cause
  or uncertainty, why the root is still open, player cost and recommendation; date each approval and
  explain the choice of shared or separate fixes for defects with one cause
  (docs/WORKFLOW.md, "Root cause, or the operator's approval") (docs/CHECKLIST.md, "Implementation").
- Every user-facing refusal the branch adds cites an approved restriction:
  `// restriction: <ID>` on the line or one of the 3 above it, and a
  `docs/RESTRICTIONS.md` row whose last cell records the operator's approval
  (docs/CHECKLIST.md, "Implementation").
- Before coding, write the requirement-trace table with each operator clause verbatim, its implementing
  design and the tests by function name; every named test must exist. Prove “same as X” with one parity table through both paths;
  use the committed receipt format for external tests (docs/CHECKLIST.md, "Implementation").
- For a change covered by a recorded decision, cite its document, item and date in the
  commit and report. Identify any reversal by a newer order and record it where the old decision lives
  (docs/WORKFLOW.md, "Design changes and recorded decisions").

### Commands, disk and hosts

- Wrap every local command in a memory and time limit
  (`systemd-run --user --scope -p MemoryMax=… /usr/bin/timeout …`); anything
  with `${var}` goes in a script file (README.md, "Rules that bite")
  (docs/CHECKLIST.md, "Eden").
- One `CARGO_TARGET_DIR` per source copy, never shared between copies of the
  same workspace; refresh sources with new file times (or clean the workspace crates before building);
  the cargo home shared per host and toolchain; `df -h /`
  checked before every build or Eden launch, stopping below 40 GB free (60 GB
  before an Eden `Up`); finished work's build products deleted with a
  manifest, while NROs, receipts and logs are kept (docs/WORKFLOW.md, "Build caches and disk")
  (docs/CHECKLIST.md, "Eden").
- In copies, link what is byte-identical and copy what differs or what the
  run writes in place (docs/WORKFLOW.md, "Build caches and disk").
- Keep one source copy per task and record the commit and tree hash in receipts. Keep archives,
  checkouts and emulator snapshots out of evidence; check run and cache eligibility and dry-run the
  removal list before a sweep (docs/WORKFLOW.md, "Build caches and disk").

### Waiting and agent workers

- To wait for a build, a boot, a slot or a file, make one blocking call that
  returns when it is done or after at most 9 minutes, then continue or call
  again. Never loop short sleeps and never poll status in between, because
  every call re-sends the whole context. Call a tool that already blocks once,
  with a long timeout (docs/WORKFLOW.md, "Running agent workers without churn")
  (docs/MACROS.md, "Test runs: the runner is ready before Up").
- End every worker brief with a done-checklist. A worker stays active through builds and runs and ends
  its turn only when every done-checklist item is PASS, FAIL or BLOCKED with
  the exact reason, or the time-box is actually spent
  (docs/WORKFLOW.md, "Running agent workers without churn").
- "Ignore context entirely; never replace an agent for it." Workers keep a
  handoff file current at row checkpoints instead
  (docs/WORKFLOW.md, "Running agent workers without churn").
- At each checkpoint record branch, commit, evidence, live state and next commands in the
  handoff. Keep it secret-free and uncommitted, with the checklist’s ignore patterns or an
  external location declared in `AGENTS.md` (docs/CHECKLIST.md, "Evidence and docs").

### Eden

- Claim in `/tmp/deluxe-surface-1007/OWNER-COORDINATION.md` before `Up` and
  release after `Down`, also after a failed run; `solo.ps1` does both. Wait
  while anyone else holds a manual claim (README.md, "Rules that bite")
  (docs/CHECKLIST.md, "Eden").
- Run at most two Eden instances per host on the Yoga, Ally, XPS and Surface, eight in all.
  Admission requires at least 10 GiB MemAvailable for the first instance and 9 GiB for a second
  (README.md, "Rules that bite") (docs/CHECKLIST.md, "Eden") (docs/EDEN.md, "Hosts are interchangeable (2026-11-27)").
- Never use profile `a`, display `:61`, or another agent's runs
  (README.md, "Rules that bite").
- The XPS defaults to 0.5x (instance settings override run settings, which override the default).
  Keep thermald on and run timed rows only on the Yoga, Ally or XPS (docs/CHECKLIST.md, "Eden").
- Profiles are hard-linked copies (`gv.py prep`, or `cp -al`); a full copy
  fills the filesystem, and only the copy is changed (docs/CHECKLIST.md, "Eden").
- Boot every Eden run with the full card lineup and all card mods. `eden_test.py go` verifies the
  newest full stamp by default; only before the first full snapshot exists may the owner explicitly use
  `--plugins-only-interim` (docs/EDEN.md, "Full card lineup on every Eden run").
- Pin Eden’s resolved release path and AppImage hash, never `current`, and name the build in
  results; runs on two builds aren't pooled without saying so (docs/EDEN.md, "What is installed").
- Every game-state wait gated on a log line or a screenshot check, between macro
  segments too; a fixed sleep only where neither exists, and then rounded up
  (docs/MACROS.md, "Hybrid: one macro per segment, a check between")
  (docs/CHECKLIST.md, "Eden").
- Read provider source files from the named commit (docs/MACROS.md, "Packet gate").
- A library-only packet uses allowlisted keys and unchanged library gates and segments and meets
  the shared-hook, read-only-call and reviewed-setup conditions. Reviewers decide whether it qualifies
  for light review (docs/MACROS.md, "Test runs: the runner is ready before Up").
- Dry-run the canonical `tools/eden-runner/runner.py` with the run’s `rows.json` and any needed
  project step hooks before `Up`. Boot with passing rows within 15 minutes of the order, or 30 if
  missing segments need recording; only those missing segments allow manual input
  (docs/MACROS.md, "Test runs: the runner is ready before Up") (docs/CHECKLIST.md, "Eden").
- At `Down`, commit rows, segments and reference shots with hashes to `eden/` and record the runner’s
  playbook commit (docs/MACROS.md, "Test runs: the runner is ready before Up").
- Eden rows use the shared ROUTES blocks; hand-built boot routes need a
  written reason (docs/CHECKLIST.md, "Eden") (docs/ROUTES.md, "How to call a block").
- Choose a starting state in order: a fixture, an existing segment or recipe, a project hook,
  then one bounded recording, named in `rows.json` `"setup"` before `Up`; `eden_test.py pace`
  stays under budget or the boot is stopped and the rows fixed
  (docs/MACROS.md, "Test runs: the runner is ready before Up")
  (docs/CHECKLIST.md, "Eden").
- Abort a run missing its precondition line and retry under the next label, with a cap on tries (docs/EDEN.md, "Queue runs").
- Game-side facts come from guest tracing on a run already happening, not a
  diag rebuild or an extra boot, except for what tracing can't see; record that reason in the handoff
  (docs/EDEN.md, "Instrument the running game without rebuilding").
- The ruleset is the shortest that covers the path under test: 1 stock, a
  1:00 limit, items, hazards and FS meter off; a longer match only when the
  test needs it, with the reason in the handoff (docs/EDEN.md, "Keep matches short").
- A row that depends on a mod in `ultimate/mods` needs ARCropolis pinned
  (docs/EDEN.md, "Mods need ARCropolis").
- At lifecycle `Down`, restore and verify the profile before releasing the claim. Prune
  only after clean release and preservation of written evidence. `eden_test.py down` checks
  pins and users before deleting eligible snapshots, stage and receipt-bound raw captures
  (docs/EDEN.md, "Down") (docs/CHECKLIST.md, "Eden").
- `console.log` is searched for `panic`, `abort`, `crash` and `Unmapped`; an
  `Unmapped Read`/`Unmapped Write` below `0x1000` or inside the plugin's
  activity window fails the lane. Check native pointer types against game bytes even after a
  clean scan. Retain `run.json` and `memory.peak` (docs/EDEN.md, "Read the results") (docs/CHECKLIST.md, "Eden").
- Each run's outputs are kept under its label (docs/CHECKLIST.md, "Eden").

### Test economy

- Missing work blocks a release. A host-tested implementation whose live proof is held up by the harness ships with the gap
  named in the notes; it is never parked as an operator decision (docs/HARNESS-LESSONS.md, "Test economy (operator rules, 2026-11-29)").
- Carry a functional Eden PASS with its run ID only when the diff touches neither the path nor its
  dependencies. Fly new branches or changed code and post a reason for each retained row before claiming
  a slot (docs/HARNESS-LESSONS.md, "Test economy (operator rules, 2026-11-29)").
- Never fly the same check on two hosts at once; the final check is one smoke
  boot of the changed rows. Fly a build as soon as it exists while the remaining gates run.
  Shipping requires both to pass
  (docs/HARNESS-LESSONS.md, "Test economy (operator rules, 2026-11-29)").
- A failed row is triaged in the boot as PRODUCT or ROUTE and re-run in place
  once; never `Down` and reclaim for a rerun. After that retry, carry and report a ROUTE failure without rebuilding
  (docs/HARNESS-LESSONS.md, "Test economy (operator rules, 2026-11-29)").
- Use the canonical runner as-is: no private launchers, base files or overlay
  layers. Record the build hash in the receipt. Row and packet tests never assert a build ID. Prepare the next
  packet during idle time (docs/HARNESS-LESSONS.md, "Test economy (operator rules, 2026-11-29)").
- Rows are grouped into as few boots as the hosts and builds allow; a failed
  row is fixed or deferred and the same boot carries on where the next row is reachable.
  Fix the batch in one go
  (docs/MACROS.md, "Test runs: the runner is ready before Up")
  (docs/CHECKLIST.md, "Evidence and docs").
- Each Eden run writes a `RESULTS.md` of 20 lines at most. The full compliance report is
  once per phase or release candidate (README.md, "Rules that bite") (docs/CHECKLIST.md, "The report").

### Evidence and docs

- "Docs: short, dated and evidence only. Don't quote the operator."
  (README.md, "Rules that bite")
- "No operator quotes, no claims beyond the tests." (docs/CHECKLIST.md, "Evidence and docs")
- The README has one paragraph, a captioned full-screen demo, the install
  path, the build commands, a license line and the AI-assistance disclaimer;
  date the caption and name the build. Use MP4 for docs, GIF for image previews only,
  and retain the 1080p evidence clip and 2–3× zoom crop
  (docs/CHECKLIST.md, "Evidence and docs") (docs/WORKFLOW.md, "6. README and evidence").
- A dated evidence doc: run labels, the build, what was done, what the log
  showed; for Eden test runs each run's `RESULTS.md` plus the runner receipts
  (docs/CHECKLIST.md, "Evidence and docs").
- For log-derived numbers, cite the command for a committed, host-tested script over the logs.
  For claims that a particular picture or mod asset is shown, compare the frame with decoded expected and stock images (docs/CHECKLIST.md, "Evidence and docs")
  (docs/GIFS.md, "Check before you use it").
- Film every Eden take with Eden's built-in MP4 recorder, never a desktop recorder, even as a
  fallback. If recording prevents the take, move
  hosts. If none can perform it, post a question with measurements
  (docs/GIFS.md, "Documentation and tutorial MP4s").

### Git, release and the card

- Publish on Forgejo (`git.syntaxbyexample.com/intpa`), never GitHub; push
  only on the operator's order; commit messages from a UTF-8 file
  (docs/CHECKLIST.md, "Git and routing").
- Never push, tag, release or write to the Switch card without the
  operator's explicit order for that action; without it the report says so
  (docs/CHECKLIST.md, "Release and card (C: the operator ordered it)").
- The user connects and disconnects the Switch; never mount, unmount, eject or remount the card.
  Only the operator starts or stops DBI or hekate UMS, except under the session grant below. Work through what they
  expose and report when the card can be disconnected (docs/CHECKLIST.md, "Release and card (C: the operator ordered it)").
- For a physical-console test, the operator decides who opens DBI for that session.
  The built-in pad route requires the operator’s recorded go-ahead bound to that run (docs/CONSOLE-TESTING.md, "DBI permission")
  (docs/CHECKLIST.md, "Physical console").
- On an ordered release, verify every asset by anonymous download and rebuild the tagged
  commit to verify the NRO byte for byte (docs/WORKFLOW.md, "7. Release and install (operator order only)")
  (docs/CHECKLIST.md, "Release and card (C: the operator ordered it)").

## Part B: what to read in full for your task

Read every section in the rows that match your work, including the activity being reviewed.
For the reference row, read the individual section when your work reaches its subject.
Read a section and its subsections unless a narrower range is named; a row includes the rows it names.

| Work | Sections to read in full |
| --- | --- |
| Every task | (README.md, "Skill and checklist"), (docs/CHECKLIST.md, "The report") |
| Design or change a plugin | (docs/CHECKLIST.md, "Implementation"), (docs/WORKFLOW.md, "Design changes and recorded decisions"), (docs/WORKFLOW.md, "Root cause, or the operator's approval") |
| Manage disk, caches or clean up runs | (docs/WORKFLOW.md, "Build caches and disk"), (docs/EDEN.md, "Down") |
| Write evidence or verify a claim | (docs/CHECKLIST.md, "Evidence and docs"), (docs/WORKFLOW.md, "6. README and evidence"), (docs/MACROS.md, "What PASS means"), (docs/GIFS.md, "Check before you use it") |
| Building and gates | (docs/WORKFLOW.md, "1. Start from a working plugin"), (docs/WORKFLOW.md, "3. Log what happened"), (docs/WORKFLOW.md, "4. Gates"), (docs/WORKFLOW.md, "Root cause, or the operator's approval"), (docs/WORKFLOW.md, "Design changes and recorded decisions"), (docs/WORKFLOW.md, "Build caches and disk"), (docs/CHECKLIST.md, "Implementation") |
| Hooks and guards | (docs/WORKFLOW.md, "2. Guard, then hook"), (docs/WORKFLOW.md, "Hooks never wait on a plugin thread"), (docs/CHECKLIST.md, "Hook safety"), (docs/HOOK-SHARING.md, "The problem"), (docs/HOOK-SHARING.md, "The pattern: one owner, everyone else registers"), (docs/HOOK-SHARING.md, "Examples already in use"), (docs/HOOK-SHARING.md, "Without a separate provider: inline-hook sharing v1"), (docs/HOOK-SHARING.md, "When the other plugin does not share"), (docs/HOOK-SHARING.md, "Testing the chain in Eden"), (docs/HOOK-SHARING.md, "Guards (what "the same guards" means in these plugins)"), (docs/HOOK-SHARING.md, "Where") |
| A plugin that runs during online play | (docs/WORKFLOW.md, "Plugins that run during online play"), (docs/CHECKLIST.md, "Online (C: the plugin runs during online play)"), (docs/EDEN.md, "Two instances (online)"), (docs/ROUTES.md, "Online pairs (`routes_online`)"), (docs/HARNESS-LESSONS.md, "Two-PC local-wireless rooms") |
| Any Eden boot: Up, results and Down | (docs/WORKFLOW.md, "5. Eden") up to “Plugins that run during online play”, (docs/MACROS.md, "Test runs: the runner is ready before Up") rules 9–10, (docs/CHECKLIST.md, "Eden"), (docs/EDEN.md, "What is installed"), (docs/EDEN.md, "Mods need ARCropolis"), (docs/EDEN.md, "Hosts are interchangeable (2026-11-27)"), (docs/EDEN.md, "Up"), (docs/EDEN.md, "Preflight and the idle watchdog (2026-11-07)"), (docs/EDEN.md, "Per-run ports and bridge qualification"), (docs/EDEN.md, "Full card lineup on every Eden run"), (docs/EDEN.md, "Drive"), (docs/EDEN.md, "Keep matches short"), (docs/EDEN.md, "Read the results"), (docs/EDEN.md, "Down"), (docs/EDEN.md, "Queue runs"), (docs/HARNESS-LESSONS.md, "Test economy (operator rules, 2026-11-29)"), (docs/HARNESS-LESSONS.md, "Verify, don't recall"), (docs/HARNESS-LESSONS.md, "Eden and the debugger") |
| Flying Eden rows that already exist | The row above, plus (docs/MACROS.md, "Test runs: the runner is ready before Up") in full, (docs/MACROS.md, "What PASS means"), (docs/ROUTES.md, "What is proven, and when to use it"), (docs/HARNESS-LESSONS.md, "Rows inherit state"), (docs/ROUTES.md, "How to call a block") before “Own steps”, (docs/ROUTES.md, "Closed-loop steps (`closed_loop.py`)") (only the receipts paragraph about `stall-events.jsonl`) |
| Finding out in the boot why an Eden row failed | The row above, plus (docs/EDEN.md, "Instrument the running game without rebuilding"), (docs/EDEN.md, "Persistent tracing (`trace.*`): the default"), (docs/EDEN.md, "One-shot tracepoint (`tracepoint.*`)"), (docs/ROUTES.md, "Closed-loop steps (`closed_loop.py`)") in full, (docs/ROUTES.md, "Game state (TrainingRooms diag build)"), (docs/ROUTES.md, "Logs that rotate") |
| Writing or changing Eden rows or a packet | The three rows above, plus (docs/MACROS.md, "Eden input macros"), (docs/MACROS.md, "Why they are fast, and where they break"), (docs/MACROS.md, "Hybrid: one macro per segment, a check between"), (docs/MACROS.md, "Packet gate"), (docs/MACROS.md, "Fixtures"), (docs/ROUTES.md, "Own steps"), (docs/ROUTES.md, "The blocks"), (docs/ROUTES.md, "What the selects need"), (docs/TILE-CURSOR.md, "Stepping"), (docs/TILE-CURSOR.md, "On the character select"), (docs/TILE-CURSOR.md, "On the stage select"), (docs/HARNESS-LESSONS.md, "Input macros") |
| Building or changing a route, macro or fixture | (docs/HARNESS-LESSONS.md, "Verify, don't recall"), (docs/HARNESS-LESSONS.md, "Input macros"), (docs/HARNESS-LESSONS.md, "Rows inherit state"), (docs/ROUTES.md, "How to call a block"), (docs/MACROS.md, "Hybrid: one macro per segment, a check between"), (docs/MACROS.md, "Offline replay and a self-test boot (2026-11-07)"), (docs/MACROS.md, "Scripted routes"), (docs/MACROS.md, "Building a new route"), (docs/MACROS.md, "Rules learned"), (docs/MACROS.md, "Editing a recording"), (docs/ROUTES.md, "Fresh stills"), (docs/ROUTES.md, "Two one-stock matches in local Smash"), (docs/ROUTES.md, "Attending one observation"), (docs/TILE-CURSOR.md, "Accepted frame-repeat pin (2026-11-16)"), (docs/TILE-CURSOR.md, "Native selection and accepted card build") |
| Filming and docs clips | (docs/WORKFLOW.md, "6. README and evidence"), (docs/CHECKLIST.md, "Evidence and docs"), (docs/GIFS.md, "Documentation and tutorial MP4s"), (docs/GIFS.md, "Test evidence"), (docs/GIFS.md, "Film a 1080p60 take (2026-11-27)"), (docs/GIFS.md, "GIFs for image previews"), (docs/GIFS.md, "Record"), (docs/GIFS.md, "A `gif` step in a test run"), (docs/GIFS.md, "Trim and shrink a GIF preview"), (docs/GIFS.md, "Check before you use it"), (docs/GIFS.md, "Caption the README demo") |
| Grading or reporting TrainingRooms rows | (docs/MACROS.md, "What PASS means"), (docs/PRACTICE-ROW-STATUS.md, "Record a visual verdict"), (docs/CONSOLE-ROWS.md, "Record a picture verdict"), (docs/CONSOLE-ROWS.md, "Results by family"), (docs/CONSOLE-ROWS.md, "Run a shared family") |
| Harness or runner work | (docs/MACROS.md, "Packet gate"), (docs/MACROS.md, "What PASS means"), (docs/MACROS.md, "Fixtures"), (docs/MACROS.md, "Offline replay and a self-test boot (2026-11-07)"), (docs/HARNESS-LESSONS.md, "Rows inherit state"), (docs/MACROS.md, "The shared runner: a helper, extended per project"), (docs/MACROS.md, "Test runs: the runner is ready before Up"), (docs/ROUTES.md, "The blocks"), (docs/ROUTES.md, "Closed-loop steps (`closed_loop.py`)"), (docs/ROUTES.md, "Proof"), (docs/HARNESS-LESSONS.md, "Test economy (operator rules, 2026-11-29)") |
| A physical console session | (docs/CHECKLIST.md, "Physical console"), (docs/CONSOLE-TESTING.md, "What you need"), (docs/CONSOLE-TESTING.md, "Configure and check"), (docs/CONSOLE-TESTING.md, "DBI permission"), (docs/CONSOLE-TESTING.md, "Run and read the results"), (docs/CONSOLE-TESTING.md, "Bridge for a paired session"), (docs/CONSOLE-TESTING.md, "Paired Local Wireless"), (docs/CONSOLE-TESTING.md, "Cleanup and recovery"), (docs/CONSOLE-TESTING.md, "How long to reserve"), (docs/ROUTES.md, "A real Switch (the same rows, the pad and OBS)"), (docs/ROUTES.md, "Hardware proof: `hw-run-1` (the real Switch, 2026-11-16 12:45–12:49Z)") |
| A release | (docs/WORKFLOW.md, "7. Release and install (operator order only)"), (docs/CHECKLIST.md, "Release and card (C: the operator ordered it)"), (docs/CHECKLIST.md, "Git and routing"), (docs/HARNESS-LESSONS.md, "Test economy (operator rules, 2026-11-29)") |
| A card install | (docs/WORKFLOW.md, "7. Release and install (operator order only)"), (docs/CHECKLIST.md, "Release and card (C: the operator ordered it)") |
| Coordinating or briefing workers | (README.md, "Delegated workers read it too"), (docs/WORKFLOW.md, "Running agent workers without churn"), (docs/HARNESS-LESSONS.md, "For coordinators writing briefs"), (docs/HARNESS-LESSONS.md, "Test economy (operator rules, 2026-11-29)"), (docs/CHECKLIST.md, "Git and routing") |
| Reviewing | (docs/CHECKLIST.md, "Implementation"), (docs/CHECKLIST.md, "Hook safety"), (docs/CHECKLIST.md, "Online (C: the plugin runs during online play)"), (docs/CHECKLIST.md, "Eden"), (docs/CHECKLIST.md, "Physical console"), (docs/CHECKLIST.md, "Evidence and docs"), (docs/CHECKLIST.md, "Release and card (C: the operator ordered it)"), (docs/CHECKLIST.md, "Git and routing"), (docs/CHECKLIST.md, "The report"), (docs/HARNESS-LESSONS.md, "Verify, don't recall"), (docs/WORKFLOW.md, "Root cause, or the operator's approval") |
| Reference, read when your work reaches it | (README.md, "The short version"), (README.md, "Rules that bite"), (docs/GIFS.md, "Historical desktop capture (2026-11-27 to 2026-11-28)"), (docs/GIFS.md, "Native takes flown (2026-11-29)"), (docs/ROUTES.md, "The CPU's coin: not proven"), (docs/ROUTES.md, "Linux host type: `harness-lib-xps-1`"), (docs/ROUTES.md, "The Surface: `harness-lib-surface-1` (2026-11-16, Up 04:33Z, Down 04:43Z)"), (docs/ROUTES.md, "Frame-repeat fix: `tile-frame-surface-2` (2026-11-16)"), (docs/ROUTES.md, "Windows host type: `harness-lib-ally-1` (the Ally, 2026-11-16, Up 03:46Z, Down 04:02Z)"), (docs/ROUTES.md, "CPU = &lt;fighter&gt;"), (docs/ROUTES.md, "Tile Cursor: L3 + B"), (docs/CONSOLE-ROWS.md, "TrainingRooms v0.5.3"), (docs/CONSOLE-ROWS.md, "Training speed and stopwatch"), (docs/CONSOLE-ROWS.md, "TrainingRooms v0.5.2 additions"), (docs/CONSOLE-ROWS.md, "TrainingRooms v0.5.3 recording rows"), (docs/CONSOLE-ROWS.md, "Optional rows"), (docs/CONSOLE-ROWS.md, "Break the Targets and waiting-room practice"), (docs/CONSOLE-ROWS.md, "Saves and game speed"), (docs/CONSOLE-ROWS.md, "CPU behaviour and displays"), (docs/CONSOLE-ROWS.md, "Local Wireless"), (docs/PRACTICE-ROW-STATUS.md, "TrainingRooms v0.5.3"), (docs/PRACTICE-ROW-STATUS.md, "Displays and Grid CPU on v0.5.3"), (docs/PRACTICE-ROW-STATUS.md, "CPU behaviour on v0.5.3"), (docs/PRACTICE-ROW-STATUS.md, "Training speed and stopwatch"), (docs/PRACTICE-ROW-STATUS.md, "TrainingRooms v0.5.2"), (docs/PRACTICE-ROW-STATUS.md, "TrainingRooms v0.5.3 recording rows"), (docs/PRACTICE-ROW-STATUS.md, "Eggs-ercise and Juggler"), (docs/PRACTICE-ROW-STATUS.md, "Hitbox choice and moving targets"), (docs/PRACTICE-ROW-STATUS.md, "Recordings, playback and drills"), (docs/PRACTICE-ROW-STATUS.md, "Solo room admission and return"), (docs/PRACTICE-ROW-STATUS.md, "Paired Local Wireless"), (docs/PRACTICE-ROW-STATUS.md, "Roster, forms and cycles"), (docs/PRACTICE-ROW-STATUS.md, "Candidate session gate"), (tools/PROVENANCE.md, "Tool provenance") |

Read the scripts under `tools/` that the task will run or copy before running
or copying them. `tools/PROVENANCE.md` gives their sources and hashes.

## Part C: before you say done

1. Build the task's checklist from `docs/CHECKLIST.md`: every **M** item,
   every **C** item whose condition holds, and for each **C** item that does
   not hold the reason it is N/A. Keep it in the handoff file
   (docs/CHECKLIST.md, "The report").
2. Run
   `python3 -I ~/ssbu-mod-playbook/tools/check/compliance.py <plugin repo> [--nro <shipped NRO>] [--base <branch start>] [--trace <design report>]`.
   Pass `--base` (the commit the branch started from) and `--trace` (the
   design report) for every branch; without them those two rows stay `agent`
   rows. Run it once per phase or release candidate, over all of that phase's
   Eden runs, not after every run.
3. Replace every `agent` row with `pass`, `fail`, `N/A: <reason>` or
   `not authorized`, each with evidence: a file, a log line or a command's
   output. A row without evidence is not a pass. Keep the finished report
   next to the evidence doc (docs/CHECKLIST.md, "The report").
4. List the failed, skipped and unverified rows in the final message.
5. Never push, tag, release or write to the Switch card without the
   operator's explicit order for that action, and say so in the report when
   the order was not given.
6. Do not claim success for anything without the evidence that shows it.
