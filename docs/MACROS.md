# Input routes and macros

2026-10-31. Two ways to drive the game to a screen. The plugin tests here
used **scripted routes**: `gv.py`/`drive.py` calls with sleeps in a short
PowerShell script. Eden also records and replays **input macros**
(`.edenmacro.json`). The best of the two is the hybrid described under
"Eden input macros": a recorded macro for each segment of the route,
replayed at game pace, with a log line or screenshot check between segments.
Use a plain scripted route while you are still building a route or when a
segment is one or two presses, and one long macro only for a sequence that
needs exact human timing. A test run never drives by hand: it plays a runner
that was ready before `Up` ("Test runs: the runner is ready before Up",
below).

## Offline replay and a self-test boot (2026-11-07)

`runner.py replay rows.json --fixture <dir>` runs one passing row's gate
steps and `steps.py` hooks against a captured fixture. No Eden, and no play
steps. `run` with `capture_fixtures` in the plan, or `capture-fixture`, writes
`out/fixtures/<row>/fixture.json` plus the screen and the source files those
checks read. `runner.py self-test rows.json --instances instances.json`
checks each row's declared start gate, then each `screen_classes` entry: the
`reach` steps, that class's gate, the row or plan `recover` list, and the
start gate again. Class names and routes are plan data. The report is
`out/self-test.json`. A plan may set `early_stop` (default 3, or false). After
that many failures of one cause the run stops with `probable shared cause`.

## Scripted routes

A route is presses and stick pushes, each followed by a wait long enough for
the next screen to load. `tools/eden-solo/to-css.ps1` goes from the title
screen to the Quickplay character select, with the hand on a fighter:

```powershell
P a; Start-Sleep 4; P a; Start-Sleep 6                                     # title, main menu
S 0 -1 250; Start-Sleep -Milliseconds 600; S 1 0 250; Start-Sleep 1        # down, right: Online
P a; Start-Sleep 12   # Online
P a; Start-Sleep 12   # Smash
P a; Start-Sleep 15   # Quickplay
P a; Start-Sleep 15   # Solo
P 'lstick,up' 150; Start-Sleep 2                                           # tile cursor: onto a fighter
```

`P` is `gv.py press` and `S` is `gv.py stick`. `-BootSeconds` waits for boot
first. `tools/eden-pair/nav.ps1` is the same route on both instances of a
pair. The fixed sleeps in these two are the old form, kept for the route's
shape; the rule under "Rules learned" is to gate each wait on a log line or
a screenshot check and sleep a fixed time only where neither exists.

### Building a new route

This is for a segment nothing reaches yet. Build it once, record it and add
it to the runner. A test run does not proceed this way ("Test runs", below).

1. Send one segment at a time with `step.ps1`, then look at the screenshot it
   takes:
   ```text
   step.ps1 -Label e19 -Name online -Steps 'b:a:4000,b:a:6000,s:0:-1:250:600,s:1:0:250:1000'
   ```
   The step forms are `b:<button>[+<button>][:wait]`, `s:<x>:<y>:<ms>[:wait]`
   and `w:<ms>`. `b:lstick+up` is the tile cursor's L3 + Up.
2. When a segment lands where it should, add it to the route script with the
   same waits. Round each wait up, because Eden runs slower with more plugins
   and while it records, or replace the wait with a screenshot check (below).
3. End the script with a screenshot (`gv.py shot`), and check that screenshot
   before you trust anything after it.

### Rules learned

- **Menus:** short 250 ms stick pushes move one item at a time.
- **Character and stage select:** use the tile cursor
  ([TILE-CURSOR](TILE-CURSOR.md)). The stick overshoots, and the D-pad moves
  the hand only a little.
- **Held inputs are leases.** `gv.py press` holds for its time, then
  releases; its lease is that time plus 500 ms. `call eNN input.reset`
  releases everything.
- **Idle players get dropped.** The game drops a player after about 30 s
  without input, and walking off the stage counts as a self-destruct.
  `gv.py keepalive eNN <stop-file> <seconds>` holds down and taps ZL every
  0.7 s until the stop file appears. `match.ps1` and
  `tools/eden-pair/chain.ps1` (several matches, answering each pop-up, through
  `drive.py keepalive`, the same loop) are built on it.
- **Wait for a log line, not a fixed time, wherever one exists.** Online
  pairing took anywhere from 2 s to 125 s. In elite-rematch's run e25, a
  press timed by sleeps landed with 3 s left on a pop-up's countdown, and the
  rematch then failed with a communication error. `chain.ps1 -DetectStart`
  waits for the detector's next `session slot=` line, and `-Watch s,y` waits
  for the plugin's diag pop-up line. Keep fixed waits only where neither a
  log line nor a screenshot check exists (shipped builds that log no
  events: `-PopupWait`).
- **Gate menu waits on a screenshot check.** The fixed 12 to 15 s per menu
  in `to-css.ps1` adds about 70 s to a route and still fails when a screen
  is late. Instead, take a screenshot every second or two, test a cheap
  marker, and move on as soon as it appears, with a cap.
  `tools/eden-solo/examples/css_check.py` is such a marker: the fraction of
  near-black pixels in the P1 panel tells Game & Watch from any other
  fighter (0.35 against 0.05 for Meta Knight), and the runner pressed A
  only once it said so. Retry the screenshot itself when it fails: the
  first one after a load can find no render window yet.
- **One driver per instance at a time.**

## Eden input macros

Eden's own guide is `docs/InputMacros.md` in the Eden build, with a tutorial,
`InputMacrosTutorial.md`, at
`/home/intpa/eden-android-timer-build/stage/docs/user/` on the Yoga. In short:

- **Record:** use **Tools → Input Macros…** (*Record new*; a 3-2-1 countdown;
  red means recording), or use the CLI: `macro record "<name>"`, then
  `macro marker --name "<point>"`, then `macro stop`.
- **Branch:** *Record from marker* replays the prefix (shown in blue) up to a
  marker, then records a new ending. The branch is a new file and the
  original is unchanged.
- **Timing:** macros count displayed emulation frames, not wall time, so a
  slow game replays them at the same game pace. They don't restore
  savestates. Loading times, random behaviour and changed menus can still
  change the outcome, so start from the same scene.
- **Play** from an explicit file, which needs no library entry, and wait for
  it to finish:
  ```text
  gv.py call e19 macro.play '{"path":"/abs/route.edenmacro.json"}'
  gv.py call e19 macro.status        # repeat until state is finished; check error
  gv.py call e19 macro.stop
  gv.py call e19 input.reset
  ```
  While a macro plays, any other input call is rejected with `input_busy`.
- **File format:** JSON with `name`, `game_id`, `player`, `duration_frames`,
  `events`, `markers`, `bindings`, `parent`, `format` and `version`.
- **Examples:** earlier automation saved many of them under
  `/home/intpa/automation01/`. For example,
  `run60/main-to-training-fast01.edenmacro.json` goes from the main menu to
  Training.
- **Receipts:** the training-lobby drivers (for example
  `/home/intpa/training-lobby-preload169/drive.py`) save each played file's
  sha256 with the run. Do the same.

### Why they are fast, and where they break

A macro replays at game pace: the route to the character select that
`to-css.ps1` walks with about 70 s of sleeps takes a macro only as long as
the game itself needs. But a macro cannot wait. Its frames count on, so when
a load takes longer than it did while recording, the next press lands on the
wrong screen; Eden's own doc lists loading times and performance among the
things that change a replay's outcome. One macro for a whole route is fast
until the day it is not, and then everything after the missed press is
wrong.

### Hybrid: one macro per segment, a check between

1. **Split the route at the loads.** Title to main menu; main menu through
   Online, Smash and Quickplay to Solo; the fighter pick; the stage pick.
   Record each segment from its settled start screen up to the last press,
   not through the wait after it, so the file holds inputs and no slack.
   Keep the files in the repo's `eden/` folder with their sha256.
2. **Play a segment:** `macro.play` with the file's path, poll
   `macro.status` until it is finished and its `error` is empty, then
   `input.reset`.
3. **Check before the next one.** Poll a cheap screenshot marker
   (`tools/eden-solo/examples/css_check.py` is one) or a log line every
   second or two until the expected screen is there, with a cap. When the
   cap passes: screenshot, stop, report. Never play the next segment onto a
   screen you have not seen.
4. **Keep segments independent.** A segment that starts from a settled
   screen can be reused in any route; a branch made with "Record from
   marker" shares its prefix with the original and cannot. Picks on the
   character and stage select stay tile-cursor steps with their `hovered=`
   check ([TILE-CURSOR](TILE-CURSOR.md)), inside a segment or as their own
   step.

### Test runs: the runner is ready before Up

2026-11-03. On the clean-room RC8 runs (lr-01, lr-02 and a Yoga pair), the
agents spent most of each hour sending one press at a time, with a model
reading a screenshot after each, and restored the whole menu state after
every row. They had applied "Building a new route" and EDEN's `step.ps1`
loop to the whole run. lr-02's batch sent 884 single presses and no macro.
The rules:

1. **Before `Up`, the runner exists and has had a dry run.** One script
   covers the whole row list. Each row names its segment files (with
   sha256), its gates (a marker or log line, with a cap) and the evidence it
   saves (screenshots, log lines, a receipt per row). The dry run happens
   offline and checks that every file exists and matches its hash, that every
   gate loads, and that each row starts on the screen the row before it ends
   on. `library-only` means every plan, row and step key is on the runner's
   allowlist and every gate and segment is an unchanged library import.
   `review.composition` lists the plan's keys, imports, setup items, rows and
   every step verbatim and in order, as a reading aid; an explicitly empty
   list is shown. The sealed manifest remains the authority and the class
   does not judge arguments.
   Shared hooks, read-only calls and a reviewed setup plan are also required; otherwise it is
   `full` with a list of private parts. This class does not change the
   dry-run result. No packet is admitted to light review by this class
   alone; the reviewers decide.
2. **Chain rows on their end state.** Order the rows so each one starts
   where the last one ended. Restore state between rows only where the next
   row needs it. The full restore happens once, at `Down`.
3. **Manual input only for a missing segment.** When a row needs a screen no
   segment reaches, build that one segment ("Building a new route"), record
   it, add it to the runner with its hash, and go back to the runner. Don't
   drive the rest of the row by hand.
4. **A model reviews at row checkpoints, not after each input.** The runner
   plays segments and checks gates by itself. The agent reads the row's
   receipt and screenshots when the row ends or a gate's cap passes.
5. **Pace check.** If no row has finished 15 minutes after the game reached
   its first settled screen, stop sending input and fix the runner. More
   presses won't fix it. A coordinator can see it in the run's
   `control.jsonl`: a run that follows these rules shows `macro.play` calls,
   not hundreds of single presses.
6. **Runner prep is time-boxed.** Up comes at most 15 minutes after the
   order when the segments exist, and 30 minutes when some must be recorded.
   Boot with the rows whose dry run passes. A dry run that fails on some
   rows is not a reason to wait: take those rows out of `rows.json`, list
   them in the handoff as deferred with the reason, and boot. Add them back
   between rows in the same boot once each one passes its own dry run. The dry run is the checks in rule 1
   and no more: extra test suites, input-pin sets and code review wait until
   after the run. (2026-11-03: the first runs under these rules spent 30
   minutes before any boot. Each agent wrote its own runner from scratch,
   one with 14 offline tests and 86 pinned input hashes.)
7. **Keep what the run built.** At `Down`, commit the run's `rows.json`,
   recorded segments and reference shots (with sha256) to the repo's
   `eden/` folder, with the playbook commit of `tools/eden-runner` it ran
   on. Don't copy `runner.py` into the repo; a copy forks the tool. Then
   harvest the proven segments into the shared library (`harvest.py`,
   below). The next run starts from them and records only what is still
   missing.
8. **Group rows into one boot.** A run's `rows.json` covers every open row
   that host and build can reach, chained on their end states. Don't run one
   row family per boot. Split into another boot only when the next rows need
   a different build, plugin set, host or profile, or when a fresh boot is
   itself the thing under test (boot-time install, first load).
   - **When a row fails**, keep going if the next row can be reached. The
     operator, 2026-11-06: "it should also not stop at the first bug if
     possible but test everything it can and fix it all in one go to avoid
     one bug fix, reboot, another, reboot etc". The runner saves that row's
     evidence and, when the next row has a start gate and a `recover` list,
     plays the list and checks the start gate. The list is whatever that
     plugin needs: a segment, a `library` route, a `run` hook, or a `ui` or
     `call` step. The plan may hold one `recover` list for every row; a row's
     own list replaces it. The same boot then runs the rest.
     `out/summary.json` lists every row as pass, fail, skipped or not run,
     with each failure's reason and evidence paths. `--rows failed` reruns
     only the rows whose receipt is FAILED, after a fix; passed rows are
     skipped. A passed row named explicitly in `--rows` runs again; an unnamed
     passed row is skipped. If a row's recovery fails but the game is still running, that
     row is FAILED without running its steps; the runner tries to recover the
     next row. It writes `STOP-INPUT` and stops when the game is no longer
     running (`running` false, or a crash).
     It does not reboot Eden. A `rows.json` with no `recover` still stops at
     the first failure. `on_failure` is `continue` or `stop`, set on the
     plan, overridden on a row, or passed as `--on-failure`. If a row can't
     be fixed within a few minutes, take it out (list it as deferred, with
     the reason). Don't shut down to retry one row.
   - **Order the batch:** cheap, independent rows first. Rows that may wedge
     the game (crash checks, teardown, long matches) go last.
   - **Set the runtime cap for a batch.** It is `config.json` `"runtime"`, in
     seconds: the lifecycle defaults to 5400 and allows up to 10800. A config
     cloned with `eden_test.py new --from` keeps its source's cap, and a GIF
     run's 1200 s cut 11-04's batch boots short. A batch boot sets 5400 or
     more.
   - **Budget the boot against the runtime cap before Up.** Give each row a
     minute estimate in `rows.json` (`"budget_min"`). Keep the sum, plus
     about 10 minutes for boot and navigation, under the cap minus `pace`'s
     5-minute margin. Rows over budget go to a planned second boot, not a
     forced one. Route-building inside a boot counts against the budget too.
     (2026-11-04: a Yoga boot spent its time building routes and hit the cap
     before its redo rows ran.)
   - 2026-11-03: Phase 1 ran 10 boots of 2–5 minutes each over four hours,
     each followed by 10–15 minutes of write-up. Rows passed but almost none
     closed.
9. **Keep the write-up per run light; do compliance once per phase.**
   - **Per run:** `RESULTS.md` of 20 lines at most: the build (resolved
     path + sha256); each row's PASS, FAILED or deferred with its receipt path
     and a one-line cause; and the `down` result (`cleanup_failures`, verify
     equal, released). Add the harvest line and the next action. The
     runner's receipts and the lifecycle journal are the evidence; don't
     restate them.
   - **Not per run:** checklist dispositions, extra inventories beyond the
     lifecycle's own verify, archive essays.
   - **Once per phase or release candidate:** the full `compliance.py`
     report with every manual row disposed, over all of the phase's runs.
   - **Coordination posts:** an inbox or status post is 5 lines at most. It
     names the run, the rows that changed state, and the next action; paths
     point to the rest.
10. **One command per run: `tools/eden-test/eden_test.py`.** Don't hand-build
    configs, state paths or caller scripts. For a local host base, verified lineup and first packet, follow
    [Run a test packet on Eden](../tools/eden-test/README.md). The operator’s
    remote staging instructions are in the [site notes](../tools/eden-test/SITE-NOTES.md).
    - `new --from <last config.json> --label <new> --rows <folder>` makes a
      fresh run folder under the host’s runs root with new state and
      work paths. It keeps the previous run's pins and checks each one's
      sha256; `--app` switches the Eden build.
    - `up <run>` does the dry run, then the lifecycle `up`. `run <run>` runs
      the rows; after a fix, `run <run> --retry`, on the same boot. `down
      <run>` does the lifecycle `down`, the harvest, a `RESULTS.md` skeleton
      of 20 lines or fewer (build, plugins, rows, the unit's exit result,
      prune, harvest, timing) and `timing.json`.
      A row may set `"role": "setup"` or `"test"`; otherwise a screen-changing
      row is setup and a same-screen row is test. Set the role explicitly
      when that default is wrong. Receipts and attempt journals record
      `role_source` as `explicit` or `default`. The Timing line and
      `timing.json` report time not covered by Up, a row attempt or Down as
      unclassified, attempts with no recoverable role as unroled, and missing
      window endpoints as incomplete timing. Timing includes matching legacy
      receipts and journal entries even for superseded row IDs
      (`attempt_ids_not_in_manifest`), and resolves missing roles from the
      attempt's own manifest (`roles_from_manifest`) or its recorded screens.
    - `all` does new, up, run and down in one go, for a batch you don't
      expect to fix mid-boot.
    - `--plugin <new build>` on `new` swaps the pinned plugin with that file
      name; `--defer-load` leaves the frontend ready for boot tracing.
    - `pace <run>` reports hand-driven inputs (control requests outside
      macro recordings, minus the runner's own hook inputs), the minutes
      since the last newly passed row and the minutes left before the run's
      runtime cap (`runtime` in the config). It exits 2 and prints `STOP`
      past 40 inputs, 15 minutes without progress, or 5 minutes before the
      cap. `run` prints it after every call. When it says STOP: Down if the
      cap is near (Eden has crashed on the cap's SIGTERM, 2026-11-03/04);
      otherwise stop steering, use a fixture, record the route once, or Down
      and fix the rows (rule 13). Retakes of clips go on a fresh boot.
    - Mid-boot fixes change `rows.json` and hooks only, never `config.json`
      or the lifecycle's `state/lifecycle.json`. If `config.json` was edited
      after Up anyway, `down` restores the Up-time config (the lifecycle
      refuses a mismatch) and keeps the edited copy as
      `config.after-up.<time>.json`.
11. **Read the game's state; don't assume it.** A row doesn't hard-code a
    fixture's roster index, fighter kind or prefetch target. It reads them
    first, from the settings or roster JSON (`json` gate, `copy`), the
    plugin's state lines (`log` gate), or a trace point. Evidence shots are
    taken after the screen settles: a `change` gate with `"stable": true` on
    the HUD, or the plugin's ready line. A first-ready frame can show the new
    body with the old HUD. (2026-11-03: lr-11 lost three rows to a hard-coded
    prefetch, a wrong roster index and a route that skipped a step. lr-12's
    Kirby/R.O.B. frames showed body and HUD disagreeing at first-ready.)
12. **Brief workers with a standing goal.** For example: "keep batching the
    open rows until each one is closed or deferred with a reason". A worker
    keeps working through its batches. It waits for a busy host instead of
    ending its turn, and posts only at row checkpoints. Restarting an agent
    that ended its turn costs minutes of re-reading. To wait for a build, a
    boot, a slot or a file, make one blocking call that returns when it is
    done or after at most 9 minutes, then continue or call again. Never loop
    short sleeps and never poll status in between, because every call
    re-sends the whole context; call a tool that already blocks once, with a
    long timeout. This includes a run in progress: wait on it that way, and
    each time the call returns read `eden_test.py pace` and the runner log,
    until the run finishes. (2026-11-04: an OpenCode worker ended its turn
    "until the retry completes"; the retry failed a minute later, and the
    worker sat idle for 11 minutes until the primary re-sent it.)
13. **Reach the starting state with a fixture, and plan it before Up.** A
    row's starting state (which fighters, which stage, which settings, which
    screen) comes from, in this order: a **fixture** (a pinned file in the
    run config, `instances[].files` with `to`, such as the plugin's settings
    JSON, or the plugin's own settings-reload fixture), an existing recorded
    **segment** or library recipe, a project **hook** that reads state and
    steps to it, or one bounded **record**ing (`record-start`, the inputs,
    `record-stop`) that then becomes a segment. Steering native menus one input
    at a time is for the case where the menu itself is under test. `rows.json`
    carries the plan, and `eden_test.py up` refuses without it:
    `"setup": [{"state": "Training, P1 Kirby, CPU Kirby", "via": "fixture",
    "ref": "files: TrainingRooms/settings.json"}]` (`via` is `fixture`,
    `segment`, `record` or `hook`; `--skip-setup-plan` only to re-run rows
    whose segments already exist). (2026-11-04: a worker spent a 20-minute
    boot steering the character select to make the CPU Kirby, 139 single
    inputs and no finished row, until the runtime cap stopped Eden; the
    plugin's settings fixture reached the same state in one step.)
    A fixture may add `"to": "user/sdmc/ultimate/TrainingRooms/settings.json"`,
    optional `"instance": "a"`, `"reviewed": {"path": "reviewed.json",
    "sha256": "..."}` and `"differs_only": ["menu.cpu_percent"]`. The
    `eden_test.py check`, `up` and `all` commands compare the actual pinned
    source for each selected instance and refuse missing or invalid files,
    wrong hashes or differences outside those paths. Direct `lifecycle.py up`
    and `runner.py dry-run` do not run this check. Paths are compared by
    component; write a key that contains a dot as a list entry. An entry
    must name at least one key.
14. **Press a chord in one frame.** A plugin that reads a button combination
    (a menu chord such as `B`+`Up`, a shortcut such as `ZL`+`Left`, the
    `L`+`R`+`A` start) sees it only when every button goes down in the same
    poll frame. Sequential `input.button` calls straddle frames and the chord
    never fires. Put chords in a macro whose events share one frame, record
    it once as a segment, and reuse it. (2026-11-04: the Ally batch lost its
    first 15 minutes to menu chords that never registered, until the worker
    built same-frame chord macros.)
15. **A row passes on the behaviour, not on its setup.** A row's gate checks
    that the behaviour under test happened. Use a machine-readable value where
    one exists: a guest tracepoint on the plugin's function (its return or
    argument per event), a log line, a HUD number. Otherwise use a frame that
    shows the event itself: the hit, the death, the respawn. "Fixture applied"
    and "clip recorded" are setup checks only. (2026-11-04: five TrainingRooms
    rows passed on their setup gates while their clips showed no respawn, no
    hit during playback, and no difference between SDI on and off. The
    coordinator's frame review caught it.)

#### Packet gate

`rows.json` names the build it was checked against in `target`: `plugin.tree`,
`plugin.commit`, and `plugin.nro_sha256`, with optional `bridge.tree` and
`bridge.commit`, `settings`, and `providers`. `target.repos` can name additional
repositories as `{"name": {"tree": "/absolute/path", "commit": "<40 hex>"}}`;
`plugin` and `bridge` are reserved names. `target.providers` may use these
names in its `repo` field, but may not redefine a built-in provider. A legacy
entry with the same repository and files (in any order), and matching optional
extraction settings, is ignored with a warning and uses the built-in instead.
Remote `go` stages the exact named commits under
`RUNS/_eden-test/stage/<label>/targets/<commit>` without rewriting rows.
When that tree exists, G2 reads it instead of the producer path and requires
HEAD to match the commit and the checkout to be clean, including untracked
and ignored files. Without a staged tree, G2 keeps using the named producer
tree and permits its working checkout to be dirty.
The trees are absolute Git
directories and the commits are full commit IDs. Provider source files are read
from the named commit, never from the working tree; the settings fixture is
read from the rows folder.

The lifecycle's Up check and `runner.py up-check`, `run`, `self-test`, and
`capture-fixture` refuse a plan without a target. `dry-run` and `replay` report
`NO TARGET` instead. Each checked runner command writes `out/packet-gate.json`
at the start. `eden_test.py check` also refuses a target NRO that is not staged
or does not contain the plugin commit's first eight characters.

Rows can declare `needs`, `gives`, and `reads` (`"<provider>:<key>"`); setup
items can declare `gives`. A segment can name its persisted input `binding`.
The plan can allow a path into another run with `allow_paths`, an entry with
the exact `path` and a `reason`. Packet-gate errors name their check:

- **G1:** a hook's call shape does not accept its arguments, or its module does
  not import on its own.
- **G2:** a declared read is not written by the target.
- **G3:** the recipe, compiled macro, and persisted binding differ; a persisted
  chord has no binding, or a chord has no settings against which to check it.
- **G4:** a path points into another run, or a local file is missing.
- **G5:** a test row has no checked effect, judged expectation, or visual outcome.
- **G6:** a need has no matching earlier giver.
- **G8:** a hook the plan reaches plays a name that is no plan segment
  (`ctx.play`) or no library macro (`routes.play`); a name declared with
  `among=` is neither; or a written name is outside its own declared set.
- **G9:** an effect hook's judge cases are malformed, disagree, or are not
  connected to that hook.

An effect hook can declare `"cases": {"judge": "judge.py:judge", "dir":
"cases/name"}`. Each JSON case supplies `args`, `files` (argument names to
relative line-file paths), `expect` (`accept` or `reject`), and optionally
`contains` for a rejection. Cases are discovered recursively; the directory
must hold only case JSON files, with data files in other formats or outside it.
The judge returns evidence for accept; a reject
raises or returns a non-evidence value. A test effect hook with no cases warns,
or refuses when the plan sets `require_cases: true`. Non-effect setup steps
and effect gates are not asked for cases.

Shared effect hooks can declare a module-level literal `EFFECT_JUDGES` mapping
each hook name to `{"judge": "function", "cases": "folder"}`. The judge is a
function in the same module, which the hook calls by name; its cases live under
`tools/eden-runner/library/cases/<folder>`. The gate runs them automatically;
packets must not declare `cases` on a shared hook. Effect hooks of every shared
module, including `fixtures`, are asked in test rows; fixture hooks in setup
rows are not.

A dependent row whose source row did not pass is not played. Its receipt says
`NOT RUN (setup): needs "<token>" from row <id>, which did not pass`.
A passing source receipt must also match the dependent row's plan identity and
instances file hash and inputs identity; otherwise it is not played and its receipt says
`NOT RUN (setup): needs "<token>" from row <id>, whose receipt is from another packet or another Up`.
Rerun the producer with the dependent using
`eden_test.py run <run> --rows <producer>,<dependent>`.
The identity hashes the library-expanded plan, excluding segment `sha256` and
`recorded` and gate `sha256` and `acquired` written during a run. It includes
the segment file and start gate changed by `record-stop`; changing those names
a different plan. The instances hash does not detect a game reload inside the
same Up. The inputs identity hashes the rows folder and canonical runner Python,
excluding `rows.json`, `out/`, caches and `packet-gate.json`, recorded or missing
segment files, acquired or acquirable gate references, and a GIF step's named
`out` file, including nested steps and recovery; G4 refuses an `out` that names
a packet input (including any `.py` or `.json`), and it is not excluded as a GIF.
The G2 undeclared-read net checks dotted subscript and `.get` keys in local
hooks when their first segment is known to a provider; `reads_ignore` can list
an exact `key` with a `reason`.

G8 follows the plan into its hooks. It starts at the functions the manifest
names (steps, recovery, failure hooks, hook gates) and follows calls and
references into the same module and into other modules of the rows folder. A
module a step names is read as a whole; a module that is only imported is read
in the functions the plan reaches. The gate resolves a play name when it is:

- written at the call, or a choice between such names (`"a" if fast else "b"`);
- a module constant, or an entry of a module table written out with constant
  keys (`TAP["A"]`; `TAP[button]` stands for every entry);
- a local set once to one of these;
- a parameter of a function, when every argument resolves: at each call the
  plan reaches, and in the step's `args` or the default where the manifest
  names the function;
- declared at the call: `ctx.play(name, among=("a", "b"))` or
  `routes.play(ctx, name, among=NAMES)` with `NAMES` a module constant. Every
  declared name is checked like a written one.

A name written at the play, a choice, a constant or a table entry with a written
key is what the play takes: it is refused when it is no segment (or no library
macro), and when it is outside the set the play declares. Names that reach a
play through a parameter, or through a table read with a computed key, are
names it may take. They refuse nothing, because a helper can send some of them
elsewhere: one that plays a plan segment with `ctx.play` and anything else
with `routes.play` is valid for a name of either kind. Such a play is checked
when every name fits; otherwise it warns until it declares its own set, and
then only the declared names are checked.

The gate knows the step context as the first parameter of every function the
manifest names, as any parameter that is given the context at a call the plan
reaches (by place or by keyword), as a local set once to it, and by the name
`ctx` or an attribute `.ctx`. Imports are followed where they stand, at module
level or inside a function, also `from helper import *`.

Any other play warns: a name built at run time, a parameter of a method, of a
nested function or of a function handed on as a value, and arguments passed
with `*`. In code the plan reaches, a `.play(` on anything the gate cannot
place warns too: a context kept under another attribute, passed with `*` or
handed on through a callback, and a play on `ctx.runner` directly. A packet
does not fly with a warning; declare the set, or call `ctx.play` on a context
the gate can follow. Code reached only through a dynamic import or `getattr`
is not read; a `ctx.play` in it stops at run time.

At run time `ctx.play` refuses a name the gate did not check for this plan,
before anything is sent, and a name outside its `among=` set. So a call the
gate could not follow stops the row; it does not play an unchecked name. A
manifest `{"play": ...}` step and `routes.play` are not restricted this way;
library macros are hash-checked by the library index. This is not a check of
every input a hook can send: a hook that calls `ctx.call("macro.play", ...)`
or `ctx.press` sends input G8 does not see. The report lists the checked names
as `plays`.

The built-in providers are `tr.menu`,
`tr.practice`, `tr.event`, `ssbu.ui` and `bridge`; the last two need
`target.bridge`. Example reads include `tr.event:fed run.p1`,
`ssbu.ui:input.ready`, `bridge:fighter status`, `bridge:input lx` and `bridge:ev`.
The `bridge` provider reads `src/proto2.rs`, `src/hooks.rs`, `src/model.rs` and
`src/runtime.rs` at the named commit.
An event can follow one leading bracket tag, as in `[Bridge] fighter entry=...`;
continuation literals without their own event contribute bare keys only.
A provider may set `block` to a schema name to take keys only from functions
writing that schema, and `helpers` to list optional files included when declared
with `mod` in a main file and present at the commit. Block keys start a literal
or follow `\n`, or are string arguments to helpers called with `out`; tagged
diagnostic literals and whole dotted values are not keys. `ssbu.ui` reads its
block writer and the pause helper when available; values of `screen` and
`focus.source` are not keys. Without `block`, dotted string literals are keys
unless a provider sets `whole_literals: false`, as the `bridge` provider does.

Every provider skips test-only code. An item is test-only when its `cfg`
condition cannot hold outside a test build: `#[cfg(test)]`,
`#[cfg(all(test, not(target_os = "switch")))]`. Such an item is left out
wherever it stands (a test module at the end of a file, a test-only `fn` inside
an `impl`), and the source after it is still read. An item under
`#[cfg(any(test, target_os = "switch"))]` or `#[cfg(not(test))]` is console code
and is read; a feature or a target in a condition is not followed. The
extractor refuses a file with `could not be scanned` when it cannot read a
condition, when a test-only attribute stands on something that is not an item
(a field, a statement, a match arm), when a test-only item never closes, or
when the file or a module is test-only as a whole (`#![cfg(test)]`).

Without `block`, a key the source builds in a format string, such as
`writeln!(out, "cpu.{entry}.ai_thinks={count}")`, is accepted for the values the
gate can read from the loop that binds each `{name}`:

- a range, `for lane in 2..=3`;
- a list written out in the loop header, `for (key, value) in [("step", a),
  ("score", b)]`: the strings at that place;
- the index of `.enumerate()`, after an optional `.skip(n)`, over such a list
  or over an array the function declares with its length, `thinks: [u64;
  CPU_ENTRIES]`.

A number is one written out or the one integer `const` of that name in the
file. So with `CPU_ENTRIES = 8` and `.skip(1)` the gate accepts `cpu.1.ai_thinks`
to `cpu.7.ai_thinks` and refuses `cpu.0`, `cpu.8` and `cpu.04`. Placeholders
bound by the same loop are taken together, pass by pass: a loop over
`[("player", "left"), ("partner", "right")]` writing `{group}.{kind}` gives
`player.left` and `partner.right` only. Placeholders of different loops combine.

A template writes no key when the gate cannot show which values reach the
write:

- a placeholder bound any other way (a function parameter, a slice, another
  iterator adapter);
- a `mut` binding;
- a loop with a `break`, `continue` or `return` in it;
- the name used inside its loop before the key is written (a condition on it,
  arithmetic, a new binding).

The G2 error for a read of that shape names the template, its line and the
reason. A `{name:…}` format or a positional `{}` in a key is not read as a
template. The gate does not follow which branch runs otherwise: a key written
under a condition on something else counts as written.
The packet gate has host tests; it has not been proven in a runtime acceptance.

#### What PASS means

With a target or `require_effect`, a test row without a judge reaches PASS only
with a checked effect. A gate can declare `effect: true`; a `run` step can
declare `effect: true` and return evidence (a non-empty dict or string, or a
number other than a boolean). A boolean, empty value or unverified hook result
is not evidence. A dictionary with `verdict` is evidence only for PASS
(case-insensitive); one with `pass` is evidence only when that value is true.
A hook's `unverified` text, `NEEDS VISUAL READ` grade or
pending visual verdict leaves the row RAN-UNVERIFIED even without a target.
A receipt records separate visual, unverified, effect and evidence blockers. A visual
read can clear only visual blockers, never a missing deterministic observation
or effect or an evidence blocker; a judge's PASS likewise clears only visual blockers. Remaining
blockers keep the row RAN-UNVERIFIED.
A row with `outcome: visual` stays RAN-UNVERIFIED until its registered picture evidence is graded;
resuming without naming it does not promote it. A setup row's PASS still means
its steps did not raise.

For a registered row movie, use `record-read` with `--film` and one to three `--at` times in seconds. The receipt retains the first verdict, movie identity, reader, cue times and observation. [Shared row grading example](CONSOLE-ROWS.md#record-a-picture-verdict)

Record a still-based read with
`runner.py record-read rows.json --out out --rows <id> --reader <who> --verdict PASS|FAIL --text "<what the still shows>" --still <out/id/still>`.
The still must be inside the row folder and match a runner capture from the same
plan and instances file; a copied capture also needs the same inputs identity.
The read stores the capture's name, hash, UTC time, scalar status snapshot and
freshness record. A read is refused when its still fails the same image integrity
and full-load checks as the judge. Both PASS and FAIL reads require a usable capture; a judge's
PASS or FAIL requires usable stills on which the verdict rests. Refused or
errored stills cannot establish either result; a judged verdict that rests on
them leaves evidence blockers. A job written without freshness records also
leaves the verdict unverified when it rests on row stills. A failed
deterministic gate stays FAILED regardless of the stills. A failed clip check
stays FAILED unless a row still it compared is unusable. The clip check compares
only usable row stills, lists exclusions, and leaves an evidence blocker when
nothing usable can be compared. The runner records
every still taken inside a row, including image-gate polling stills, as a
capture with one `status` call after each. Without a game-frame source the
freshness is `unverified` and remains usable; that is not frame-freshness proof.
The judge and clip check use a still only when its file is present, readable and
passes an integrity check and fully loads as an image, its freshness record is
usable and, where recorded, its SHA-256 matches the file's bytes. Clip and dense
frames must also decode.
An image counts as evidence only if the whole file is there: a PNG must end with its IEND chunk and a JPEG with its end marker.
Without PIL, the PNG check refuses unsupported metadata and non-PNG formats.
Evidence blockers belong to the latest judge pass; earlier ones are kept under
`evidence_attempts`. The judge is shown only usable row stills and clip frames; excluded stills are
listed in the job and the receipt. A judged row with no usable image is
unverified. A verdict is taken only from a judge run that exited successfully
and wrote it in that run. A new pass withdraws the previous verdict first; a
pass that does not finish leaves the row unverified. Earlier results are kept
as `verdict.attempt-<n>.json` and `done.attempt-<n>.json`.
The still's recorded path or a unique same-row hash selects its capture.
To reuse another row's still, declare a named clause in `visual_captures`
and map it to the source row and capture name, for example
`"visual_capture_sources": {"return": "setup:after-cancel"}`. At review,
supply `--capture setup:<recorded filename>`. This clears only the named clause.
A judge, when configured, decides those rows instead.

2026-11-27: shared hook modules include `routes:` ([ROUTES](ROUTES.md)),
`fixtures:` and `film:` ([GIFS](GIFS.md#film-a-1080p60-take-2026-11-27)).

#### Fixtures

The shared `fixtures:recording_role` hook checks the Recording page or popup
and gives `recording.role=<role>` or `recording.popup.role=<role>` respectively.
`fixtures:guard_first_use` advances a cold wizard behind its state reads and
gives `guard.ready` for the default `guard_edge` game, or `practice.ready=<game>`
for another game. `fixtures:mark_before_room` records the native main-menu
epoch and bridge-log offset immediately before `routes:wireless_room`; it gives
nothing. `fixtures:seeded_room` reads the waiting host, settings and native
waiting battle, and checks the last stage line after that mark. It gives
`lobby.practice=on`, `partner.behavior=<behavior>` and `lobby.stage=<stage>`.
`partner.behavior` is the stored panel value; this fixture does not read the
partner's effective Behavior.
By default it uses the mark in this row; `mark_row` names an earlier row under
`out/`. Fixture gives apply to later rows.

`fixtures:fresh_watch` captures a finite bridge fighter window after a fresh
native roster baseline; `fixtures:cpu_standing` requires a still grounded Wait
fighter and gives `cpu.standing`. `fixtures:partner_effective` checks every
sample's `eb` and `ab`, records (but does not gate) the `cpu` flag, and gives
`partner.effective=<eb>`. Stored Behavior 1 (Stop) has `eb=1 ab=1`, and stored
Behavior 7 (Attack) has `eb=34 ab=34`; no other mapping is established.

To install a saved take before load, pin a reviewed TrainingRooms library root
through the run config's `files` using the existing setup `via: fixture`
mechanism, and give `"take:<name>"` in that setup item's `gives`. No hook records
a take yet.

Before game load, the offline seed command writes a new settings file without
changing its base:

```
/usr/bin/python3 -I tools/eden-runner/fixtures.py seed --base settings.json --out seed.json --behavior 7 --stage 3
```

The optional `--partners` defaults to 1. The writer refuses an inherited
custom Direct stage and refuses to overwrite its output.
`window_from_wait` selects a consecutive grounded Wait stream window after its
first observation, which is a baseline and is not counted. Capture at least one
sample before the desired window: 300 Wait samples from the first report 299 of 300. The
`take-p1-ground-jump` and `take-p1-jump-only` library macros use X for Jump;
the run's control binding has not been verified. Host tests do not prove
runtime behavior. Not covered: the live take-recording hook, a CPU take,
Training CPU behaviour, other bridge providers, or comparing
a saved take with the pinned input list (it comes with the take-recording
hook, against a real saved take).

#### The shared runner: a helper, extended per project

`tools/eden-runner/runner.py` runs the rows; `tools/eden-lifecycle` does
`Up` and `Down` and writes `instances.json` (each instance's control socket
and the files its gates read). A run writes `rows.json` and, for anything
its plugin needs that the runner doesn't have, **project step hooks**: plain
Python in the plugin's repo, `eden/steps.py`.

- **Hooks are the flexible part.** A step `{"run": "eden/steps.py:open_defaults",
  "args": {...}}` gets the runner's tools: `call`, `press`, `stick`, `play`,
  `gate`, `ui`, `shot`, `wait_log`, `ssh` and `log`. Write the plugin's own menu
  navigation and checks there, freely. They still run inside the row, so
  stop files, the pace cap and `actions.jsonl` apply. Add `"check": true`
  when the hook verifies the screen it leaves.
- **Remote commands:** `ctx.ssh(host, command, timeout=60, input=None)` opens
  a bounded shared SSH master and sends the command once. `host` is an SSH
  alias or `user@host` made of letters, digits, `_`, `.`, `@` and `-`, starting
  with a letter, digit or `_`. `command` is a non-empty command-line string
  or list of strings; `timeout` is greater than 0 and at most 900 seconds.
  It returns `{"returncode": int, "stdout": str, "stderr": str, "seconds": float}`
  for a completed remote command, including a non-zero application result.
  Transport failure instead raises a named stop and records a diagnosis in
  `ssh-diag.md` and `actions.jsonl`. A timed-out command may still be running
  on the host; inspect it before sending another. The command is never replayed.
  Because an arbitrary alias does not identify its target OS before login,
  this call does not retry a failed master on any target.
  Write it for the host's login shell: Yoga uses PowerShell and XPS uses bash.
  PowerShell login shells map non-zero results to 1, so do not rely on a
  particular non-zero exit code there. The action log records the argv, not
  command output or stdin. Fixture replay refuses this live-only call.
  Do not spawn `ssh`, `scp` or `rsync` yourself: dry-run will refuse it
  once G10 is merged from its separate branch.
  For example, instead of a direct subprocess in a join hook:

  ```python
  result = ctx.ssh('tr-yoga', ['Get-Content', '/path/to/room.json'], timeout=30)
  if result['returncode'] != 0:
      raise RuntimeError('could not read the room handoff')
  room = result['stdout']
  ```
- **Bring only generic needs to the shared tool**: something any plugin's
  test would want (a new gate kind, a frontend operation). Add it with a
  test in `test_runner.py`. Don't copy or fork `runner.py`.
- **Change the shared tools in a worktree** (`git worktree add`), never in
  the playbook clone itself: live runs execute the tools from that clone,
  so a half-edited file there breaks someone's `up` or `down`.
- **What stays fixed:** a test run doesn't drive one input at a time with a
  model looking after each. Scripted inputs in a hook are fine. Lifecycle
  hygiene and the pace check also stay.
- **Record while exploring:** `runner.py record-start rows.json --instances
  … --segment <name>`, then drive by hand (`step.ps1`, the GUI), then
  `record-stop … --segment <name> [--start-gate <gate>]`. The segment lands
  in `rows.json` with its sha256, ready for `play` steps and harvest.
  Exploration stays interactive; what it finds becomes reusable.

```text
python3 -I tools/eden-runner/runner.py dry-run eden/rows.json
python3 -I tools/eden-runner/runner.py run eden/rows.json --instances <state_dir>/instances.json
```

- **Steps:** `play` a segment (`macro.play`, wait for it to finish, then
  `input.reset`), `gate`, `shot`, `copy` (save an instance file into the row
  folder), `wait_ms` (only where no gate exists), `library` (a shared-library
  segment by name), `gif` (record an image preview or run an existing GIF
  recipe; [GIFS](GIFS.md)), `mark`
  (a "before" shot for a `change` gate), `json_diff` (compare a file with an
  earlier `copy`), `ui` and `call` (Eden's frontend and allowed control
  methods) and `run` (a project hook, above).
  A step has one kind. Further kinds register on `Runner.step_handlers`.
- **Recording:** a segment whose file is missing but which has a `recipe` is
  recorded on its first `play` (`macro.record`, then the recipe's inputs,
  then `macro.stop`). Its sha256 is written back into `rows.json`, and
  every later use plays the file. Recipe inputs are the only single inputs
  the runner ever sends. Eden takes `lease_ms` of 1..10000
  (`CLIControl.md`, "Controller input"; `edenctl.py` passes that field on
  `input.button` and `input.stick`). Sending the same input again replaces
  the expiry, so a long hold — a `frames` hold, or a wall hold whose lease
  would pass 10000 — is a run of leases, each at most 10000 ms, renewed
  before the current one expires. A `with_stick` hold does not add its
  margin on top of 10000. If recording fails, the partial macro is deleted
  and the segment is left without a sha256, and the row fails with that
  error. A later `play` of a file that still has no sha256 fails the row
  the same way; it does not raise `KeyError`.
- **Gates:** `log` (a regex over lines the row wrote), `json` (expected
  values in a file such as the settings), `image` (a region compared with a
  reference shot), `hook` (a Python check such as `css_check.py`), `change`
  (a region that differs from a `mark` and has settled), `ui` (a matching
  frontend widget) and `status` (Eden's `status` fields).
  A `text` gate matches the newest text-setter trace record for a pane written during the row.
  - Prefer a log line.
  - For an image gate, pick a region that doesn't animate. The default
    tolerance is a mean difference of 8 per colour byte; an exact match is
    only allowed with `"static": true`. The title screen's attract mode
    failed two exact-match attempts on 2026-11-03. `"scale": "fit"` on the
    gate, or on the plan, scales the live frame to the reference's size when
    the sizes differ and the aspect ratio matches, then compares. The ROI
    stays in reference coordinates. A reference that is already the ROI
    (`reference_is_roi`) does not contain the frame: set `"frame": [1280, 720]`
    to the size those coordinates were captured at. The live frame is scaled
    to that size, then cropped. If the mean difference is still over the
    tolerance, both crops are compared again at half their size. That matches
    a 640x360 shot and a 1280-wide shot of a frame rendered at 0.5x (upscaled
    and blurrier). A different screen, such as the title or a demo, still
    fails. It is off unless set. The receipt records that scaling, including
    the half-size compare when that is what passed. Tolerances stay as written.
    A hook gate that
    returns bare `True` checks the row without leaving screen or log
    evidence; the receipt warns, and the row still passes. Return a line, a
    count or a small dict from the hook when a later reader should see what
    passed. Rows differ, so the warning is not a failure.
  - Capture reference shots from the run itself, at the same resolution,
    or set `"scale": "fit"` when one reference is compared with a 0.5x
    frame or another 16:9 capture.
- **Start checks:** every `play` needs one. That's a gate on the same
  instance since the last play, a `start_gate` on the segment, or an
  explicit `"unchecked": true`. On 2026-11-03 lr-03 recorded title→main
  while the game sat in the attract-mode intro movie.
- **Idle game:** left idle on the title (or during a long hold), the game
  plays its attract-mode intro movie. Both runs on 2026-11-03 hit it. Give
  the first gate of a run, and the first gate after any pause in driving, a
  `"recover": "<intro-cancel segment>"`. A failed gate then plays that
  segment once and checks again.
- **References not taken yet:** an image gate with `"acquire": true` and no
  reference file saves the settled screen as its reference on first visit.
  The runner then stops after that row with `REVIEW` (exit 4). Look at the
  new references once, then run again.
- **Shared library:** `tools/eden-runner/library/index.json` holds proven
  segments and gate references for the game, with sha256 and start/end
  screens. Rows use them with `{"library": "<name>"}` instead of recording
  them again. At `Down`, add the segments a run proved (rule 7):
  `python3 -I tools/eden-runner/harvest.py eden/rows.json --label eNN`
  copies every segment and gate used in a PASS row, with sha256, the gates
  before and after each segment, and the run label. It leaves existing
  entries alone unless you pass `--replace`.
- **Stopping:** a failure writes the row `FAILED`, with a screenshot, the
  tails of the logs that row's gates read, and `trace.counters` plus
  `trace.read` when that instance is tracing. `failure_evidence` on the plan
  or the row changes what is collected, and `on_failure_hook` (a project
  hook) can add paths. The run continues when the next row has a start gate
  and a `recover` list; otherwise it writes `STOP-INPUT` and exits. A
  `rows.json` that does not declare `recover` behaves as before. Fix what
  failed, delete `STOP-INPUT` if it was written, and run again, or pass
  `--rows failed` to rerun only the failed rows. Rows with a PASS receipt
  are skipped. A `STOP` file in the output folder stops the runner before
  its next input; a coordinator can use it. The 15-minute pace cap is built
  in (`--pace-minutes`). The exit code is nonzero if any row failed.
- **Evidence:** every control call goes to `out/actions.jsonl`. Each row
  writes `out/<row>.json`, and its screenshots, copies and clips go to
  `out/<row>/`. `out/summary.json` lists every row.

### Editing a recording

The file is plain JSON. `events` is a sparse list of changed samples, each
with `frame`, `buttons` (a bit mask), `sticks` (`lx, ly, rx, ry` in −1..1),
`triggers` and `motion`; only changes are stored, so a held button is one
sample with its bit set and a later one with it cleared. `duration_frames`
is the total length and playback runs to it.

- **Safe edits:** cut idle time by subtracting the same number from every
  later `frame` (the example file under `/home/intpa/automation01/peer10/`
  waits 2,068 frames, 34 s, before its first input); drop a wrong press by
  removing both its press and its release sample; shorten a hold by moving
  its release sample earlier; trim the tail by setting `duration_frames` a
  few frames past the last event.
- **Keep:** frames ascending and distinct, every press paired with its
  release, `game_id` and `player` as recorded, and at least one displayed
  frame between samples. Eden keeps no sub-frame timing and may drop an
  input shorter than one displayed frame.
- **Then:** save it as a new file with a new `name` (the library remembers
  paths), replay it from the same scene with a screenshot at the end before
  trusting it, and record its sha256 like any played file.
- **Limits from Eden's doc:** recording auto-saves at 60,000 changed samples
  or 216,000 frames; macros do not restore savestates; playback owns the
  controller until it finishes or `macro.stop`; keyboard and gamepad
  shortcuts need Eden focused, so drive playback through the control API.
