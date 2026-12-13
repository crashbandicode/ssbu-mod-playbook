# From idea to the Switch card

2026-10-31. The path gsp-visualizer, ssbu-quiet-elite-switch, elite-rematch
and ssbu-tile-cursor took (all at `git.syntaxbyexample.com/intpa/<name>`).
Most of the speed comes from reusing their layout and tooling instead of
starting over.

## 1. Start from a working plugin

| Piece | Copy from | Notes |
| --- | --- | --- |
| `Cargo.toml` | gsp-visualizer | See below. |
| `rust-toolchain.toml` | gsp-visualizer | `1.98.1`, with rustfmt and clippy. |
| `src/lib.rs` | gsp-visualizer | Declares the modules; `runtime` is `#[cfg(target_os = "switch")]`. |
| `src/model.rs` | — | Pure code, host-tested: the version string, the site table with each site's 64 bytes from 13.0.5, parsing and formatting. |
| `src/runtime.rs` | — | Switch only: `#[skyline::main]`, version check, guards, hooks, logging. |
| `src/share.rs`, `src/chain.rs` | gsp-visualizer | Hook sharing and chaining. The same files are in quiet-elite-switch; see [HOOK-SHARING](HOOK-SHARING.md). |

`Cargo.toml`:

- `crate-type = ["cdylib"]` only.
- `skyline = "=0.6.0"` under `[target.'cfg(target_os = "switch")'.dependencies]`.
- `panic = "abort"`.
- Release profile: `opt-level = "s"`, `lto = true`, `codegen-units = 1`. `"z"` is smaller and does more calls;
  use it only as [CHECKLIST](CHECKLIST.md) says (measured).
- An empty `diag` feature.

Whatever doesn't touch the game belongs in `model.rs`. `cargo test` checks it
in seconds, and Eden is then needed only for what needs the game.

**cdylib only.** If the crate types include `rlib`, Cargo skips LTO for that
crate without saying so, and the code LTO would have dropped stays in the
resident image, which the game's heap pays for on every boot. Eleven repos
were changed on 2026-10-31. Shaderdb-probe went from 1,081,344 to 618,496
bytes resident, with the same exports. Add `rlib` only when something must
link the crate, which no plugin here does. A test or example that needs a
module includes it by path:

```rust
#[path = "../src/model.rs"]
#[allow(dead_code)]
mod model;
```

## 2. Guard, then hook

Finding a new site is reverse-engineering work (the `reverse-engineer-anything`
skill covers it). This guide starts once you have the offsets. Each plugin
here installs only what it can show is safe:

- **Game version:** must read `13.0.5` (`model::SUPPORTED_VERSION`).
  Otherwise the plugin logs `result=unsupported_version` and returns.
- **Site bytes:** each hooked site, each called function and each
  instruction the hook relies on is compared, 64 bytes at a time, with the
  13.0.5 bytes. Other plugins' hooks are allowed as
  [HOOK-SHARING](HOOK-SHARING.md) describes. A site that fails is left
  alone, and the log says which site.
- **Hook placement:** hook after a function's prologue instead of at its
  entry, which leaves the entry free for plugins that replace it
  (ssbu-tile-cursor `docs/HOOKS.md`).
- Give every exported hook symbol the plugin's prefix. TrainingRooms and Eden Connect
  both exported `frame`, which sent Quickplay into the wrong callback and crashed the game.
- **Call before hook:** prefer calling a game function to hooking it.

**Before you choose a site, check the card.** The plugins on the card are
copied in `/home/intpa/gsp-visualizer-work/card-20261031/`, as of
2026-10-31 and before the shaderdb-probe removal. For a newer set, use the
local copies an MTP preflight keeps. Then run:

```text
python3 -I tools/build/scan-offsets.py <folder of NROs> 1a1c118 147fb64
```

It lists every NRO that refers to an offset, or to one within 0x40 of it. If
another plugin does, follow [HOOK-SHARING](HOOK-SHARING.md): register with
that plugin's hook, or share the site, so both plugins keep working.

The scan is a first look, not the guard. It finds an offset only as a
32- or 64-bit constant or a MOVZ/MOVK pair (low half first, within 8
instructions), and only in the copy you give it. Offsets built another way
and plugins that reach the card after the copy don't show
(ssbu-quiet-elite-switch reached it after elite-rematch's copy). What
protects a site is reading its words at install time, in every load order,
and logging the result per site, as [HOOK-SHARING](HOOK-SHARING.md)
describes. Test that path in Eden with the diag stand-ins (`foreign=`).

### Hooks never wait on a plugin thread

A game hook (`#[skyline::hook]` or an inline hook) never blocks on a lock
that a plugin thread can hold. The hook `try_lock`s and skips its work
when the lock is busy, or reads a value the plugin side published (an
atomic, a published copy like TrainingRooms' `hos_lock::Published`, a
lock-free mailbox). The plugin side never waits for the game either.

- **Why:** the game's MainThread waits for some task groups by spinning,
  not sleeping. If such a task runs a hook that waits on a plugin lock,
  and the plugin thread holding it shares MainThread's core, the holder is
  never scheduled again: the game hangs for good. Horizon schedules
  strictly by priority, so a console is expected to hang the same way; it
  hasn't been seen on a console yet. A hook on MainThread itself frees
  its core when it waits; the trap is a hook on a worker (TaskWorker)
  thread. So every hook counts as exposed unless a trace shows it only
  ever runs on MainThread. Such a hook may be listed by name in the
  check's exceptions, with the trace's run label and hit counts. A hook
  the trace never reached stays exposed.
- **Seen in TrainingRooms rc.6 (2026-11-09).** The Quickplay
  waiting-area freeze (`rc6-qpf3`, read through the GDB stub):
  - MainThread spun on core 0 in a task join;
  - TaskWorker1 waited in the UI tick hook on the menu lock `EDITED`;
  - `tr-menu`, holding `EDITED`, was runnable on core 0 and never
    scheduled.

  It struck after 37, 39 and 70 menu loops in three runs. A Training-entry
  freeze right after a `mii-catalog` hand-off, into locks the per-frame
  Mii hooks take, is very likely the same class (no stack yet).
- **The symptom:** Eden keeps running, but the game stops presenting
  frames and the plugin's logs stop, its own watchdog's included (its
  threads starve on the same core).
- **How to find it:**
  - Trace the hook with `thread_id` and `core_id` ([EDEN](EDEN.md),
    "Instrument the running game without rebuilding") to see which game
    threads run it.
  - For a hang, boot with Eden's GDB stub (`core.use_gdbstub` before
    `game.load`; the stub and tracing can't be on together) and dump every
    thread when it freezes. Look for a core that spins, a hook waiting on
    its lock (state Arbitration), and a plugin thread that holds the lock,
    runnable but never scheduled.
  - `/home/intpa/smash-training-lobby/artifacts/phase23/rc6-eden/rows-hang-qp/gdbdump.py`
    (on the Surface) takes that dump without gdb.
- **How to check it:** a test that walks the plugin's call graph from
  every hook and from every plugin thread's entry, and fails when a lock a
  hook's reach takes blocking is also taken by a plugin thread's reach.
  - TrainingRoomsForUltimate's `tests/hook_locks.rs` and
    `tests/lock_order.rs`, on `tests/common/callgraph.rs` (on `main`), are
    the reference.
  - They follow helpers that take a lock for their caller.
  - A seeded fixture must fail.
  - A source scan can't see calls through `dyn`, trait objects or stored
    closures: list those edges in the test by hand.

## 3. Log what happened

- **Install line:** one line at boot, to `sd:/ultimate/<plugin>/events.log`
  and the Skyline log:
  ```text
  <tick> plugin=gsp-visualizer/0.3.0 … result=installed heap_allocations=0
  ```
  It covers each site's outcome, and `heap_allocations` comes from a
  counting global allocator. Hooks shouldn't allocate.
- **Events:** one line per event, in the diag build. The hook puts the line
  in a static buffer, and a writer thread appends it to the file.
- **Screen and state lines for tests:** a plugin with its own menus or
  modes logs one line whenever its screen or state changes, e.g.
  `screen=defaults page=2` or `mode=waiting slot=3`. Test gates key on those
  lines (`tools/eden-runner` log gates, or `wait_log` in a step hook)
  instead of screenshots, so they survive a menu redesign, another
  resolution or another host. Design these lines with the menu.
  gsp-visualizer and elite-rematch keep the buffer and the thread out of the
  shipped NRO, which writes only its install line; ssbu-tile-cursor, an Eden
  tool, writes every 100 ms.
- **Eden-only switches:** these go behind `--features diag`, which reads
  `sd:/ultimate/<plugin>/diag.txt`. They are never in the shipped NRO.

Eden checks then read lines instead of interpreting screenshots
(ssbu-tile-cursor `docs/EDEN-TEST.md` is the model).

## 4. Gates

Run one cargo subcommand per call, with `CARGO_TERM_COLOR=never` and
`CARGO_TERM_HYPERLINKS=false`. On a host that runs Eden, also run each call under `nice -n 19` with
`CARGO_BUILD_JOBS=2`, so an Eden `Up` can be admitted beside it ("Running agent workers without churn", rule 8):

```text
cargo test
cargo clippy --all-targets -- -D warnings
cargo build --no-default-features
cargo skyline build --release              # target/aarch64-skyline-switch/release/lib<name>.nro
cargo skyline build --release --features diag   # the Eden diagnostic build, kept in its own dist/ folder
```

`python3 -I tools/build/nro_size.py <nro>…` prints the resident size
(`.text`+`.rodata`+`.data`+`.bss`). That is what the plugin costs the game's
memory.

### Root cause, or the operator's approval

Fix the root cause. A fix that leaves the root in place is a workaround.
Examples:
- a guard or skip around the failing path;
- a restriction on what the player can pick, or in which order;
- a relaxed check or a tolerance;
- a lint `allow`, or code gated behind a feature to quiet a warning;
- a setting turned off.

Some workarounds are fine and some are not, and the operator decides which.
Before one ships, give the operator:
- the root cause, or what is still unknown about it;
- why the root isn't fixed now;
- what the workaround costs the player: latency, a restriction, wrong
  colours, a feature off;
- your recommendation.

List the approved ones, with the approval date, in the evidence doc.

When several defects come back to the same cause (the same native field,
the same assumption the game makes, the same lifecycle step), look for one
abstraction that owns that cause before you fix each site on its own.
Examples are a module that owns every write to a native structure, or one
contract that every reader goes through. Then say whether the abstraction or
the separate fixes are the better choice, and why.

2026-10-31 example: "Kirby only in the first slot of a window" avoided a hang
in the game's copy registry. The root was that the plugin built a state the
game never builds (Kirby as the second body of an entry). The fix builds
valid states instead, and the player's rotation order stays free.

### Design changes and recorded decisions

Plugin repos keep decisions in their specs and decision logs (a spec's open
questions, `MENU-DRAFT.md`, a `DECISIONS.md`). Before a change alters
something a decision covers (where assets come from, what a menu shows,
which fighters or stages a feature allows), find that decision and cite it
in the commit and the report: the document, the item and its date. A newer
order from the operator wins, but name the conflict plainly ("this reverses
SPEC-core-07 Q16, 2026-11-01: portraits read at run time, nothing baked")
so the operator decides knowing both, and record the new decision where the
old one lives. A citation names where the decision was made: the document
and item, or the order's message and time.

### Build caches and disk

A cargo `target/` directory reaches 5–20 GB for a large plugin. On
2026-10-31 the Surface filled to 100% (2.8 GB free) from build caches that
finished work had left behind, one per experiment, worker and build copy,
plus unpacked source copies kept next to identical archives. Deleting them
freed about 106 GB.

- **One target per source copy:** give each source copy (worktree, stage,
  worker copy) its own `CARGO_TARGET_DIR` and reuse it for every build of
  that copy. Share only the cargo home (registry and git checkouts) per host
  and toolchain. Never point two copies of the same workspace at one target:
  cargo names a workspace's own crates by their path relative to the
  workspace root, so every copy's crate gets the same artifact name, and it
  judges freshness by file times. A build then links another copy's crate,
  and tests pass or fail on code the copy does not contain (2026-10-31: E0432
  on a module the copy had, 70 s after the same tests had passed in it).
- **Refresh sources with new file times:** `tar -x`, `cp -p` and `rsync -a`
  keep old times, so cargo can judge stale output fresh. Unpack with
  `tar -m`, or run `cargo clean -p <crate>` for the workspace's own crates
  before the next build.
- **Seeding a target from another copy's** saves rebuilding dependencies.
  Copy it while holding the compiler lock, so you don't copy a half-written
  build, then run `cargo clean -p` for the workspace's own crates straight
  away. `cp -a` keeps the seed's file times, and anything the seed built
  after you unpacked your sources looks fresh.
- **One copy of the source per task.** Keep either an unpacked stage or its
  archive, not both.
- **No source copies with the evidence.** A receipt records the commit and
  tree hash. It never holds a source tarball or a copied checkout, which git
  can always rebuild. Evidence keeps the run's `out/` receipts, never the
  emulator profile snapshot. Raw takes go once the clip is cut. On
  2026-12-01, 326 source tarballs (0.6 GB each), profile snapshots and raw
  takes had added 60 GB to `artifacts/` in nine days.
- **Check before you build:** run `df -h /` before a build or an Eden
  launch, and stop below 40 GB free. The lifecycle refuses an Eden `Up`
  below 60 GB (`disk_floor_bytes`).
- **Standing cleanup rule** (proposed 2026-11-16, after the Yoga and XPS sweep; operator: "we shouldn't be out of
  space if we've been cleaning up properly"):
  - **Run folders** (`/home/intpa/eden-runs/<label>`): once Down has pruned the copies and removed the run's
    stage copy and bound raw recordings ([EDEN](EDEN.md), "Down"; 2026-11-25), the folder still holds
    `out/`, the receipts and `post-run-*`. Delete it when **all** of these hold:
    - its release is proven (RESULTS `released=True`, or a ledger RELEASED for its lifecycle token);
    - it is at least 6 h old;
    - no process uses it;
    - an artifacts manifest or receipt cites the label (the harvest exists on the Surface).
    Pinned input folders (`inputs-*`, `_*-inputs`) stay while any config pins them.
    `eden_test.py check`, `up` and `all` refuse active pins, instance sources or games in another run folder unless
    its name starts with `_` or `--allow-volatile-pins` is given; move pinned `inputs-*` folders to `_<name>/`.
  - **Lane caches** (`/home/intpa/build-hosts/lanes/<lane>`): each lane deletes its own cache when its branch
    merges or the lane ends. Another worker may delete a cache only when it is unused, unwritten for 6 h and not the
    newest dir of an active lane family.
  - **The sweep:** first a dry-run table per host (path, size, last write, the reason, the evidence), then exactly
    that list, then before/after free space. Never touch Games, `.steam`, `.codex`, `.local`, `.cache`,
    `eden-assets`, other projects' folders, playbook clones or the Eden install.
- **When the work is done:** delete its build products and keep the NROs,
  receipts, logs and reports. Write a manifest of what you deleted.
- **Copies:** link what is identical and copy what is not ([EDEN](EDEN.md),
  "Link what is identical, copy what is not").

## 5. Eden

Follow [EDEN](EDEN.md):

1. Boot every Eden run with the full card lineup and all card mods (operator, 2026-11-28).
   Follow [Full card lineup on every Eden run](EDEN.md#full-card-lineup-on-every-eden-run)
   for the newest full stamp and the first-mount exception.
2. Script the route ([MACROS](MACROS.md)) and pick fighters or stages
   exactly ([TILE-CURSOR](TILE-CURSOR.md)).
3. Read `events.log`, take screenshots and keep the 1080p evidence clip
   with a 2–3× zoom crop. Use the original recording for documentation
   MP4s. Record a GIF only where an image preview is required ([GIFS](GIFS.md)).

For a sanity check before shipping, use the card's full plugin set, play one
match to the results screen and back, then check each plugin's install line
and Eden's `console.log`.

### Running agent workers without churn

These rules come from the TrainingRooms Phase 2/3 day (2026-11-04). It
started 14 worker sessions in 8 hours. Most of the lost time was restarts,
re-reading, workers stopping early, and Eden routes rebuilt from scratch, not
the work itself.

1. **One persistent worker per Eden host.** Give each host (Surface, Yoga,
   XPS, Ally) one worker with a standing goal: "keep closing the rows I send you
   until each one is PASS, FAIL or BLOCKED with a reason" (MACROS rule 12).
   New rows and follow-ups go to **that session** as messages; don't start a
   fresh worker for them. Coding follow-ups go back to the worker that wrote
   the code.
2. **Ignore context entirely; never replace an agent for it** (operator
   2026-11-05).
   - **The tool compacts by itself when it needs to,** so the same primary
     and the same workers run for the whole campaign.
   - **Context belongs to the operator.** No agent watches, reports, measures
     or acts on its own or another session's context, and none compacts,
     recycles or hands off because of it. Ignore the clawo broker's
     `contextPercent`.
   - **Workers keep a handoff file current at row checkpoints:** what is done,
     the routes and segments built, the open rows, and the live run state
     (claims, run folder, build hashes).
   - (2026-11-04: two workers were replaced as "out of context" on that meter
     while at 265K and 428K real tokens. Each replacement re-read everything.)
3. **Every brief ends in a done-checklist.** Each item is PASS, FAIL or
   BLOCKED with the exact reason. A worker ends its turn only when every item
   has one of those, or when the time-box is actually spent. "Time-box" is not
   a reason to stop 50 minutes into 2.5 hours. A worker never ends its turn
   while a build or a run is in progress. To wait for a build, a boot, a slot
   or a file, it makes one blocking call that returns when it is done or after
   at most 9 minutes, then continues or calls again. It never loops short
   sleeps and never polls status in between, because every call re-sends the
   whole context. A tool that already blocks is called once, with a long
   timeout. Nothing wakes a worker whose turn has ended.
4. **Name the existing navigation kit in every Eden brief.** Pointing at
   the playbook in general isn't enough. Name the tile cursor plugin
   ([TILE-CURSOR](TILE-CURSOR.md)), the runner's segment library, the
   project's own hook sets (for TrainingRooms, `eden/lr*-shared`, which
   includes pilot arming), and settings fixtures. (2026-11-04: the primary's own Ally brief said "set fighters at the character
   select" without naming the tile cursor, and the repo's tile-step hook sent
   L3 and the D-pad as two calls in different frames, MACROS rule 14. In
   these tools `lstick` in a button list is the L3 click, the tile cursor's
   modifier, not stick steering.)
5. **A shared route library, committed as soon as something works.** A chord
   macro, a menu route, a fixture or a hook that works goes into the project's
   library (for example `eden/<phase>/lib/` with a one-line index) and is
   committed right away. Workers read the index and reuse before they build.
   On 11-04 three workers each re-learned same-frame chords (MACROS rule 14),
   the fighter fixtures and the menu routes.
6. **The coordinator enforces the Up deadline.** It is 15 minutes, or 30 when
   segments must be recorded (MACROS "Test runs" rule 6). Past it, interrupt
   the worker and redirect it: Up now with the rows that need no new route,
   record the missing routes inside that boot (MACROS rule 13), and mark
   unstaged rows BLOCKED.
7. **Watch for stalls, not blips.** The coordinator's watcher alerts on:
   - direct input outside the runner;
   - a provider or turn error **with no worker activity in the 2 minutes
     after it** (OpenCode retries most blips by itself);
   - a worker **quiet for 12 minutes without updating its report**.

   Anything else needs no action.
8. **Hosts take turns.** The lifecycle permits at most two Eden instances on each of the four hosts (operator, 2026-12-01).
   On the Ally, the 2026-11-28 memory check found 9.4 GiB available with one Eden and 18.0 GiB committed
   of a 24.95 GiB commit limit. A second Eden adds about 9.7 GiB of commit, so Windows has to grow the page file. The ledger admits a second claim only when the open one is the lifecycle's own (`host=<h> lifecycle=<token> Eden lifecycle admitted`, each run with its own profile copy); a manual or foreign claim still blocks (operator 2026-11-04). Compiles may run beside Eden when the host has headroom (operator 2026-11-10: "if there's headroom it should be
   allowed"):
   - **Build at low priority.** On an Eden host, run every cargo call under `nice -n 19` with two jobs
     (`CARGO_BUILD_JOBS=2`), so the emulator keeps the CPU.
   - **What the lifecycle admits.** While compilers run, it admits an `Up` only when every compiler process runs at
     nice 10 or higher, and MemAvailable covers the instance floor (10 GiB for the first instance, 9 GiB for a second;
     on the Ally a configured floor can raise but not lower the second-instance minimum)
     plus a compile reserve.
     - The reserve's default is 4 GiB, measured from a two-job TrainingRooms build and test on the Surface (peak 2.43 GiB); set `compile_reserve_bytes` in the config to change it.
     - An un-niced compiler still refuses the `Up`. A Windows host reports no nice value, so any compiler there refuses
       it.
     - A running Eden is never stopped by a compile; only Ups are checked.
   - **Performance-sensitive runs** set `"perf_sensitive": true` in the config. The lifecycle then refuses an `Up`
     while any compiler runs, as before. These runs (timed sessions, drills, grading, frame data) go only to the Yoga,
     the Ally or the XPS.
   - Gate runs for a new head write to a **new folder**, so NRO paths and hashes that running Eden workers pinned stay
     valid.
9. **The coordinator accepts on evidence it has seen.** It looks at the
   frames and log lines itself, and decodes the source for any asset claim
   ([GIFS](GIFS.md)), before closing a row. A worker's PASS on a visual
   criterion is a request for review.

### Plugins that run during online play

Follow "Rules for plugins" in `ssbu-desync-detector`'s
`docs/WHAT-IS-CHECKED.md`: draw no checked random number, don't skip or
reorder native code that draws one, and change no simulated state. Then test
both ways:

- **In the match:** the detector's replay test (the same replay with and
  without the plugin, `cargo run --example compare`).
- **Online-only paths** (results, pop-ups, rematch, matchmaking), which a
  replay can't reach: a same-PC pair (`tools/eden-pair/local_pair.ps1`, TLS
  on, the rating runtime). One console runs the plugin and the other
  doesn't, and both run the detector. Play the changed path to its end, so
  the session after it is checked too. For elite-rematch that meant playing
  the rematch, then answering No on both consoles.
- **Server state:** where the path depends on it, seed it
  (`-SeedS`/`-SeedY slot:rating`) so the game takes the path by itself,
  instead of forcing it in a diag build.
- **Pass:** every session on both consoles ends with
  `sync_end … desync_seen=0`, at the same `frame=` on both.

## 6. README and evidence

- **README:** one paragraph on what the plugin does, a captioned full-screen
  MP4, the install path, the build commands, a license line and the
  AI-assistance disclaimer. Use a smooth GIF only where an image preview
  is required ([GIFS](GIFS.md)).
- **Evidence:** `docs/EDEN-RESULTS.md`, `VALIDATION.md` or `docs/SAFETY.md`,
  dated, with the run label, the build (commit or NRO sha256), what was done
  and what the log showed. For an online plugin, include the detector's
  result on both consoles.
- **Numbers from the logs:** every number the evidence cites should come out
  of a script in `tools/` that reads the logged files, so a reviewer re-runs
  it and a later run set updates the doc without anyone's transcript. Test
  the scripts on the host with synthetic fair data, and name the command
  next to the numbers. ssbu-gnw-judge-log
  (https://git.syntaxbyexample.com/intpa/ssbu-gnw-judge-log) is the model:
  `judge_table.py`, `window_table.py` and `match_report.py` turn the
  plugin's TSV logs into the tables its README cites, and
  `test_judge_table.py` checks them, including that a planted bias is
  flagged and a fair draw is not.
- **Wording:** short, no promises beyond the tests, no operator quotes.

## 7. Release and install (operator order only)

- **Version:**
  - Bump the minor version for each build that changes what is on the card.
  - Use an annotated tag.
  - Create a Forgejo release containing the NRO, `manifest.json`,
    `SHA256SUMS.txt` and, for some repos, an SD-card zip. Examples are in
    `tools/release/examples/`.
  - The Forgejo credential comes from `git credential fill` and stays in
    memory.
  - Check each asset by downloading it anonymously.
- **Provenance:** to find out what is on the card, rebuild the suspected
  commit. The build is reproducible, so a byte-identical NRO identifies it.
- **Release wording (2026-12-05).** Put **Hardware tested:** on the release
  page when the release code ran on the operator's Nintendo Switch.
  Hardware evidence carries forward for unchanged code. State what was
  tested and give the measured numbers where available. Keep scope details
  in the folded results table. Leave the visible summary to the observed
  results, without caveats that cast doubt on work already tested. A run
  with a plugin installed supports a claim about that session. Claim that a
  particular feature ran only when the evidence shows it.

  > that's being too strict. It's the same code and comparable projects that do less and crash more don't even have a testing ledger. There's no reason to cast doubt when we've tested things more than other projects.

  — Operator, 2026-12-05

- **Switch:** the Switch is plugged into the Surface, with DBI's MTP
  responder running (or the card mounted through hekate UMS or a card
  reader).
  - **The user connects and disconnects it.** Only the user starts or stops
    DBI or hekate UMS, unmounts the card or ejects it. The agent works on what
    the user exposed and reads and writes the SD directly: `gio list`, `info`
    and `copy` on DBI's SD Card over MTP, or the files under the mount point
    (reads with O_DIRECT). It never runs a mount, unmount, eject or power-off
    command (`udisksctl`, `gio mount`, `umount`, `eject`), and never remounts
    the card to check a readback: it reads the card in place. If the card is
    not visible, it stops and asks the user. When the last phase is done, the
    report says the writes are complete and that the user can disconnect the
    Switch. `tools/check/compliance.py` fails a repo whose scripts carry such
    a command.
  `tools/switch/` holds the scripts:
  - `upgrade2-mtp.py` replaces an NRO.
  - `remove-mtp.py` removes one, archiving it first.
  - `deploy-mtp.py` adds a new one. Its name, data folder and expected
    sha256 are set in the script (gsp-visualizer's).
  - `upgrade2-ums.py` replaces an NRO when the card is mounted as a USB disk
    instead (hekate Nyx UMS, or a card reader): the same phases and receipts,
    with `mount` in the approval file, an atomic rename into place and a
    `verify <dir>` phase that re-reads every file the install touched. Every
    read of the card skips the page cache (O_DIRECT), so readbacks show what
    the card holds, and the card stays mounted throughout.
  - `replace-exefs.py` replaces Skyline's loader file (`exefs/subsdk9` or
    `exefs/main.npdm`, the only two targets) over DBI MTP, or over a mounted
    card with `"transport": "ums"`. It is `upgrade2-*.py`'s transaction for a
    file that is not a plugin: `preflight`, `install` and `verify`; local
    copies of the whole `exefs/` folder, the plugins, the protected configs and
    any `extra_protected` data files (for example the Training Modpack's
    `save_states.json`); the rollback copy at
    `<data>/backups/pre-<new16>.<name>` (put `data` outside `exefs/`, for
    example `ultimate/skyline_exefs`); the target and every copied file read
    back, and the old file put back and read back when one differs. Its tests
    run against a fake card tree (the real `gio` on a `file://` directory, plus
    a fault-injecting wrapper): `python3 -I tools/switch/tests/test_replace_exefs.py`.
  - `swap-ums.py` swaps one installed plugin NRO for another on a mounted card
    (remove + add as one transaction, for two plugins that must not be installed
    together): `preflight`, `install` and `verify`. It archives the old NRO on
    the card first (`<data>/backups/removed-<old16>.nro`, read back), stages the
    new one, removes the old, renames the stage into the plugin folder and adds
    the new plugin's data files (`ultimate/<folder>/<file>`, never overwriting,
    never an import marker `migration.json`). Local copies and readbacks cover
    the plugins, `exefs/`, the protected configs, `extra_protected` files and any
    `watch` tree (every file up to 30 MB hashed, the rest listed), and free space
    is checked. A mismatch or an interrupt after the first removal undoes the
    swap in reverse (data files made by this run, the new NRO, the old NRO put
    back and read back); the card ends fully swapped or as it was. The same tool
    with `remove` and `add` exchanged undoes a completed swap. Tests on a fake
    card tree: `python3 -I tools/switch/tests/test_swap_ums.py`.
  Each of the others runs `preflight <dir>` and then `install <dir>` (`remove` for
  removal) from a folder holding the NRO and an `operator-approval.json`
  (`operator_order`, `operator_install_authorized`, `name`, `data`, `old`,
  `new`):
  - **Preflight:** lists the card and keeps local copies of every plugin and
    of the protected config files. It checks that the installed NRO's sha256
    is `old`.
  - **Install:** keeps a rollback copy on the card at
    `<data>/backups/pre-<new16>.nro` and writes the NRO. It then reads back
    the new NRO, every other plugin and the protected files.
  - **The receipts** are JSON files in that folder. If a receipt already
    exists, the phase refuses to run again: inspect it first.
  - **Steps:** `tools/switch/examples/` copies the folder to the Surface and
    runs each phase over ssh. One writer at a time.
  - **Several files in one install** (an NRO and Skyline's loader): one
    transaction per file, each with its own folder, and a fresh preflight right
    before each install, because a later preflight must copy the earlier file's
    new bytes. Write the loader file last: a bad loader stops every plugin from
    loading, so it is the file whose failure you want to roll back with
    everything else already verified. Each tool prints its disconnect line
    after its own install; the user is told to disconnect only after the last
    verify.
