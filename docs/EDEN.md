# One Eden instance you can drive

2026-10-31. Tools: `tools/eden-solo/` (gsp-visualizer's copies). Each run has
a label `eNN`, and every file a run writes is named after it.

On the Linux machine with Eden and your game files, start at the playbook repository root. Follow [Run a test packet on Eden](../tools/eden-test/README.md) for the example config, conditional target staging and first run. The installed machines and run history below are operator site notes.

## What is installed

- **Eden:** the Eden-GIF build at
  `/home/intpa/Applications/Eden-GIF/current/Eden.AppImage`.
  - On 2026-11-13 the Surface, the Yoga and the XPS all had `current` at
    `20261113-973abf9c2e3f-unmapped-stop-lan2c-svc-x8-x17-gdbstub-2f315fc4b7d9`
    (AppImage sha256 `2f315fc4…`). Like every build from
    `20261103-063f1b80bb2c-persistent-tracing-6a0c80d2b858` on, it has
    persistent guest tracing (`trace.*`, below). Check the host's own
    `current`.
  - The XPS (`ubuntu-xps`, Ubuntu 26.04, Iris Xe, added 2026-11-06) is a
    Linux executor like the Surface: config `"host": "xps"`, `"hostname":
    "ubuntu-xps"`, `"ledger_ssh": "tr-yoga"`. It runs two Eden
    instances at a time, like the Surface and Yoga (operator 2026-11-06: "the
    default should just be what yoga can do. I'm not using it to game it's for
    development"). Use the TR-owned `tr-yoga` alias: the Yoga DNS name returns
    Wi-Fi first, which lost up to 36% of packets on 2026-11-24 and stalled
    logins before authentication. Yoga Wi-Fi was switched off at 02:57Z on
    2026-11-24; DNS may still answer old Wi-Fi addresses, and wired IPv4
    `192.168.0.166` is not in DNS. The Claw alias must not be used for TR runs.
    - Run `xps-dual-02` (2026-11-06, an online pair, match and rematch, at 1x)
      ended cleanly on both instances: `desync_seen=0`, the rematch connected,
      MemAvailable stayed at or above 12.8 GiB. The pair ran about 53
      simulated frames/s.
    - The lifecycle boots every XPS Eden at 0.5x (`core.resolution_setup` = 1,
      `Res1_2X`) before `game.load`, with `settings.save` and a readback beside
      the volume mute. Operator 2026-11-06: "yes, make half res the XPS
      default". Thermald stays on. A run or an instance may set
      `eden_settings` to `{"core.resolution_setup": <integer>}`; the instance
      value wins over the run, and either value wins over this default.
      Surface, Yoga and Ally keep their boot settings unless the run or that
      instance sets the key.
    - At load, thermald `--adaptive` cuts MMIO PL1 to 15 W. 29.5 W and 40 W
      were idle readings. `xps-dual-03` (0.5x, thermald on) ran a median of 59.3 simulated
      frames/s. `xps-dual-04` (0.5x, thermald off) ran about 60, at 100 °C.
    - Timed (performance-sensitive) rows go only to the Yoga, the Ally or
      the XPS ([WORKFLOW](WORKFLOW.md) rule 8).
    - The 13.0.5 update NSP was added to `~/Games/Roms/Switch Rom Updates and
      DLC` on 2026-11-06. Before that the XPS booted 13.0.3, and every
      13.0.5-guarded plugin refused.

    Its profile, game and display helper sit at the same paths as on the Yoga.
  - A run pins the resolved release path and the AppImage's sha256, never
    `current`, and names that build in its results. Runs on two builds
    aren't pooled without saying so.
  - Its `tools/` has `edenctl.py`, the control client, and `eden-run.py`, the
    bounded launcher.
  - Its `docs/` has `CLIControl.md` (the whole control API), `InputMacros.md`,
    `ELITE_RATING_TESTS.md` and `GUEST_TRACEPOINT.md` (see "Instrument the
    running game without rebuilding" below).
- **Profile:** `gv.py` copies source profile `b` of the Yoga
  (`/home/intpa/ssbu-desync-1029/profiles/b`) to
  `/home/intpa/gsp-visualizer-work/profiles/y`. Game content is hard-linked
  and everything else is copied. Only the copy is ever changed. Profile `s`
  is a copy of `y`, for the second instance of a pair.
- **Never copy a profile in full.** The game content alone is tens of
  gigabytes, and one plain copy per profile or per run fills the filesystem.
  Hard-link it (`gv.py prep`, or `cp -al` for a copy by hand) and copy only
  the small parts that change: config, saves, the plugin folders. Check a
  copy with `du -sh` against `du -sh --apparent-size`; the first number
  should stay small.
- **Link what is identical, copy what is not.** This applies to any copied
  tree, not only game content:
  - Hard-link a file when it is byte-identical to its source and the run
    will not write it in place: game content, NROs, archives, unchanged
    sources.
  - Give a file its own copy when its content differs, or when the run
    writes it in place: saves, an INI or config the plugin or Eden rewrites,
    shader caches, logs. A write through a hard link changes every copy that
    shares it.
  - After `cp -al`, replace each file the run will write with a real copy
    before the first boot.
  - On 2026-10-31 a dedup pass hard-linked about 105 GiB of byte-identical
    files across this workspace's profile copies, with nothing lost.

## Mods need ARCropolis

Every launcher here (`gv.py prep`, the lifecycle behind `eden_test.py`) moves
each NRO already in the profile's `plugins/` aside and installs only the
pinned list. A mod in `ultimate/mods/` (stage, fighter, UI, sound) loads only
through ARCropolis, so a run that tests anything a mod changes pins the card's
`libarcropolis.nro` (`ac3e05a3…` on the card since 2026-11-08 02:37Z; the older
card snapshots under `/home/intpa/ssbu-cpu-pilot-install/` hold the previous
`92171b2f…`). Prove the mod loaded on the game's own
screen in the same boot (for a stage: the native stage select) before judging
the plugin's view of it. Without the pin the run shows stock assets and the
check proves nothing (2026-11-04, TrainingRooms RC10).

## Hosts are interchangeable (2026-11-27)

The same commands, rows and receipts run on the Surface, the Yoga, the XPS
(Linux) and the Ally (Windows); what differs is in this table and nowhere else.

| What | Linux hosts | The Ally (Windows) | Where it lives |
| --- | --- | --- | --- |
| Control endpoint | Unix socket `run-<key>/control.sock` | named pipe `\\.\pipe\eden-life-<token>-<key>` | `runner.py` `default_client_factory` (`PipeClient`) |
| Eden launch and stop | a `systemd --user` unit, main PID first | a scheduled task in the interactive session, inside a kill-on-close Job | `lifecycle.py` `Host` / `WindowsHost` |
| Screen | a private X display per run | guests share the panel in interactive session 1 (two guests in `ally-slot2-6767`); stills use `screenshot_target: "screen"` | lifecycle config; `routes.frame` |
| Where the lifecycle runs | on the host | on the host, asked for by the Linux controller; the ledger stays on Linux | `lifecycle.py` `forward_windows`; `eden_test.py` relay |
| Listener owner (bridge) | `ss -ltnp` | `netstat -ano -p TCP`, matched against the Job's `eden.exe` | `host_os.tcp_listeners`; `routes._bridge_on_owned_listener` |
| Bridge log collector | Claimed guest user service with a guest pidfd. Standalone uses `start_new_session`. | `DETACHED_PROCESS`, new process group, break away from the SSH job | `host_os.detached`; `routes.bridge_on` |
| File locks | `flock` | `msvcrt.locking` | `portable_lock.py` |
| Film capture | Eden built-in MP4 recorder over the control endpoint | Eden built-in MP4 recorder over the control endpoint | `film.py` refuses desktop capture and Eden builds without the MP4 recorder. [Filming rule](GIFS.md#documentation-and-tutorial-mp4s) |
| Child Python | `python3 -B -I` | `python.exe -B -X utf8` (packet imports use `-I -B`) | `eden_test._python`, `host_os.python_flags` |
| Runs root | `/home/intpa/eden-runs` | `C:/home/intpa/eden-runs` | `host_os.RUNS_ROOT` |
| Staging from the controller | rsync | one tarball over scp, unpacked with `tar.exe` | `eden_test._go_remote_with_mux` |
| Follow-up commands | on the host, or `eden_test.py remote …` | `eden_test.py remote …` from the controller only | `eden_test.cmd_remote` |
| Admission beside a compile | allowed when every compiler is niced and memory covers the reserve | refused beside any compiler or a running WSL | [lifecycle README, "Compiles beside an Up"](../tools/eden-lifecycle/README.md#compiles-beside-an-up-2026-11-10) |
| Lobby rows | supported | not yet: the interface check is Linux-only and the lifecycle adds an inbound Block rule; pass `--no-lobby` | `eden_test.host_interface_problem` |

On the Windows executor, use the Python 3.12 launcher to create a virtual environment in a directory you can write. Install Pillow there so isolated packet checks can import it.

```powershell
py -3.12 -m venv 'C:\Eden Runner\venv'
& 'C:\Eden Runner\venv\Scripts\python.exe' -m pip install Pillow
```

On the controller, pass `--windows-python 'C:\Eden Runner\venv\Scripts\python.exe'` to `eden_test.py go` and each `eden_test.py remote` command, including Down. Place the option before the remote operation. The same option applies to `lifecycle.py --ssh`. Keep the environment available until cleanup completes.

**The commands:**

- `go --host <h>`: stage, new, Up, rows, report.
- `go --prepare`: everything before Up, claims nothing; then `remote --host <h> --label <l> fly [--down]`.
- `go --down`: Down after the rows, pass or fail.
- `--detach` on `go`/`remote`: the controller runs as user unit `eden-go-<label>`; `peek --label <l>` shows status and log tail; `stop --host <h> --label <l>` writes the runner's `STOP` file so a `fly --down` reports and Downs.
- `collect --host <h> --label <l> --to <dir> [--films]`: copy the evidence, with films if asked.
- `--eden-setting core.resolution_setup=<n>`: set the Eden resolution.

Each host needs `<runs root>/_eden-test/base.json`; the Ally's was written on
2026-11-27 with Windows pins `windows_job`, `windows_control`, `windows_python`,
`interactive_session` and `allow_inbound_block`, and no display.

The Ally's WSL is also a gate host; look with `wsl.exe -l --running` (it does
not start the VM), and never run a command inside the distro to probe.

## Up

```text
pwsh -File tools/eden-solo/solo.ps1 -Action Up -Label e19 -Nro a.nro,b.nro [-Diag diag.txt] [-Seeds 82:1700]
```

`solo.ps1` does these steps in order, and stops at the first one that fails:

1. Checks the coordination file for another owner's open claim.
2. Checks for an Eden already running on this host, that display `:68` is
   free, and for at least 10 GiB of MemAvailable.
3. Writes a `CLAIMED:` line naming the run and the profile.
4. Runs `gv.py prep`:
   - moves every NRO already in the profile's `plugins/` into
     `plugins-set-aside-gsp-visualizer/`, then installs the `-Nro` list;
   - renames the earlier output folders of gsp-visualizer, ssbu-tile-cursor,
     ssbu-quiet-elite-switch and elite-rematch to `.before-eNN`, so each run
     starts with fresh logs;
   - copies `-Diag` to `ultimate/gsp-visualizer/diag.txt` and
     `ultimate/ssbu-quiet-elite-switch/diag.txt`;
   - writes `PREP-eNN.json`.
5. Starts a rootful X display `:68` and takes the Yoga GPU lock.
6. Runs `gv.py launch` (bounded `eden-run.py`: 8 GiB, 5,400 s, background
   mode, socket `runs/eNN/control.sock`) and writes `LAUNCH-eNN.json`.
7. Calls `game.load` with the game's XCI.

`-Seeds slot:rating` seeds the rating runtime, for example to put a fighter
in Elite Smash. The details are in Eden's `ELITE_RATING_TESTS.md`.

## Preflight and the idle watchdog (2026-11-07)

`tools/eden-lifecycle/lifecycle.py preflight` checks the config's pins, game
base, optional update version, optional playbook commit, memory, disk,
compilers, ledger claims and a declared display. It writes nothing. `up` runs
the same pin and game checks before it creates state. Before game load, Up reads back each instance’s live volume and saved profile.
The preflight lines in `lifecycle-up.log` show both mute checks.

### Per-run ports and bridge qualification

`eden_test.py go` leaves display and bridge choices for lifecycle admission.
While holding the host port-claim lock, Up scans other run folders' port and
display pins, live TCP listeners, and live X display sockets. It allocates a
GDB stub port and bridge port per instance. A display helper gets a free display;
without a helper the declared existing display stays fixed. Up writes each
bridge port to `state/bridge-port-<instance>.txt`, records the assignments in
`state/port-allocation.json` and the claim receipt, then launches Eden. A packet
that pins a GDB or bridge port already bound on the host is refused with the
port and conflict in the error. Down marks the reservation released only after
the owned Eden and display have stopped and the lifecycle claim is released.

Requesting the stub is still optional. For stub-on rows, the shared runner reads
GDB port assignments from `instances.json`, so fixed
packet defaults cannot make two runs share the same stub. Before the first
bridge request, capture verifies that the connected listener belongs to this
run's Eden PID, then binds the received hello boot to this run's lifecycle token
and checks that identity on reconnect; a foreign PID or boot is a hard error
and receives no request. The hello is learned from the connection because the
bridge sends it only to a connected client. `bridge_on` waits
for the game's `running` and `loading_complete` status signals and bridge
chord-ready state before it sends the On chord. The stub-on Title witness shares
the absolute deadline recorded by `routes:load_game`, so its GDB kick, load wait,
first Title observation, and the post-Plus opening skip and prompt use one cap.
The post-Plus 10-second wait cannot extend that load deadline. If a same-boot rerun finds an
On event without a receipt, it requalifies the current Title state without
sending a second toggle. When `load_cap` is omitted, Up allows 300 seconds on
every host; an explicit run-config value wins.
Backup and restore handling is unchanged.

### Full card lineup on every Eden run

`tools/eden-test/card_lineup_snapshot.py` creates the canonical read-only card
snapshot at `artifacts/phase23/card-lineup/<YYYYMMDD-HHMMZ>/`. Run it only after
the operator mounts the card; it reads the card and never writes there. Each
stamp contains the plugin NROs and `plugins/SHA256SUMS.txt`, every regular file
under `ultimate/mods/`, `ultimate/arcropolis/config/` (including extensionless
workspace and preset fields), ARCropolis TOMLs outside logs, cache and
`resources/`, and regular files under `ultimate/arcropolis/resources/` outside
its logs and cache. The `resources/` subtree is classified only as resources,
never as ARCropolis configuration. This includes
required resources such as `config.json`, Arcadia menu layouts, and the menu
message table. Logs and generated caches are excluded. `CARD-SHA256SUMS.txt`
covers the assets. Each stamp's `README.md` records its source root, including
when it comes from the read-only card mirror. The snapshotter hard-links identical
files already present in earlier stamps.

`eden_test.py go` selects the newest full stamp by default, verifies it, and
records the stamp, hashes, file counts (including ARCropolis resources), and payload bytes in `config.json` and
`REPORT.md`. It hard-links staged inputs through the host's content-addressed
cache, shared by later runs. The stamp and cache stay read-only. Lifecycle
hard-links plugin NROs into each private SD, but copies every pinned file under
`user/sdmc/ultimate/` into a writable, run-private file. Eden opens SD files
read-write, so mods, ARCropolis config and resources cannot share an inode with
the stamp or another run. TrainingRooms settings/saves, logs and caches remain
private too. NTFS supports same-volume hard links for plugin NROs; a
cross-volume or unsupported link uses a verified copy. Windows sources carrying
the read-only attribute use a copy if needed for safe deletion; shared attributes
are never cleared. Each prepared instance records actual linked and copied pin
bytes in its lifecycle journal; the report totals them. A plugins-only stamp is
not a full lineup.

**Temporary first-mount mode:** until the first full snapshot exists, an owner
may explicitly pass `--plugins-only-interim` to `eden_test.py go` to use the
newest stamped plugins-only snapshot. The mode refuses as soon as a stamped
snapshot contains `ultimate/` or `CARD-SHA256SUMS.txt`, even if a plugin-only
stamp is newer. No default or silent fallback is permitted, and
`--no-card-lineup` remains refused. The run receipt and report record exactly
`card_snapshot: plugins-only (awaiting first full snapshot)`. Once the operator
creates the first full snapshot, remove the interim flag and use normal full
card-lineup staging.

The snapshot command is:

```text
/usr/bin/python3 -I -B tools/eden-test/card_lineup_snapshot.py --card-root '/run/media/intpa/SWITCH SD'
```

**Compiles beside an Up** (operator 2026-11-10; [WORKFLOW](WORKFLOW.md) "Running agent workers without churn", rule 8):

- While compilers run, `up` is admitted only when every compiler process runs at nice 10 or higher, and MemAvailable
  covers the instance floor plus the compile reserve (4 GiB by default, `compile_reserve_bytes` in the
  config).
- `"perf_sensitive": true` refuses any compiler, as before.
- Preflight prints the check:
  - the compiler line gives the processes seen with their nice values, or the reason it fails (an un-niced count, or
    `perf_sensitive`);
  - the memory line gives the floor, the reserve and the headroom left, for example
    `OK memory: <n> bytes available, floor 10737418240 + compile reserve <r>; headroom <h>`.
- Build on an Eden host under `nice -n 19` with `CARGO_BUILD_JOBS=2`. `watchdog --execute`
Downs an instance that sits idle outside a declared safe state (default five
minutes) or that a declared detector calls a demo. A config that declares
`watchdog` still Downs after `idle_s` while the instance waits in Training
for a lane, unless a `state_probe` rule sets a state listed in `safe_states`.
The rule needs a line the plugin keeps printing in that state. A line printed
only on a change does not hold the state. TrainingRooms' `[FrameStrip] shown=`
is one, and the 2026-11-07 Surface boot never printed it at all. In Training,
the TrainingRooms diag build prints `[FrameStrip] p1 status=` on `diag_log`
when Player 1's busy status changes:

```json
"safe_states": ["training"],
"state_probe": {
  "source": "diag_log",
  "rules": [{"pattern": "\\[FrameStrip\\] p1 status=", "state": "training"}]
}
```

The release build prints no such line. On a release window, rely on the demo
detectors and a longer `idle_s`. The probe sees the last 40 lines, so the
state lasts only while such a line is still in that window. A `new-files` detector
keeps its baseline across sidecar polls. A `log-line` detector searches that
same 40-line window, so one demo line keeps matching until the action ends
the sidecar or the line scrolls out. A missing control log
counts from Up, not from the epoch. Park is an optional declared button or
stick sequence. The receipt is `state_dir/watchdog-receipt.json`. A config
that declares `watchdog` starts that loop from `up` unless `watchdog.auto`
is false. `status` shows the unit. `down` stops it, and so does the action
the watchdog takes. A run may declare extra instance files, for example
`"sources": {"gates": {"beside": "diag_log", "name": "practice-gates.log"}}`.

## Drive

```text
gv.py shot  e19 css            # screenshot of the game -> tools/eden-solo/shots/e19/<HHMMSS>-css.png
gv.py press e19 a              # tap (120 ms); press e19 lstick,up 150 = L3 then Up, held 150 ms
gv.py stick e19 0 -1 250       # left stick x y for ms (positive y is up)
gv.py tree  e19                # visible Qt widgets
gv.py call  e19 status         # running/loading, fps; any control method by name
```

`shot` takes a name, not a path. Look at the screenshot before sending more
input: menus load at different speeds, and one missed press puts every later
input on the wrong screen. `step.ps1 -Label e19 -Steps 'b:a:4000,s:0:-1:250'`
sends a short burst of input and then takes one screenshot. That is the
basic loop for exploring a screen or building one route segment. A test run
doesn't use it: it plays a runner, ready before `Up`, that replays recorded
segments and checks each screen itself ([MACROS](MACROS.md), "Test runs: the
runner is ready before Up").

## Instrument the running game without rebuilding

2026-11-03. To learn a game-side fact (what a register or field holds at an
instruction, whether a branch runs, when a lifetime ends), trace the game
that is already running. There's no plugin rebuild and no extra boot. Adding
prints to a diag build and booting it again for each question cost one fork
whole days of boots.

### Persistent tracing (`trace.*`): the default

Builds from `20261103-063f1b80bb2c-persistent-tracing-…` onwards (the Surface
first) keep up to 256 trace points armed at once and stream every hit to a
JSONL file. The release's `docs/GUEST_TRACEPOINT.md` is the reference;
`edenctl.py` in its `tools/` is the client.

- **From boot, to see plugin start-up:** launch with
  `--trace-config <run>/trace.json`. `tools/eden-lifecycle` does this when
  an instance in its config has `"trace": {"points": [...], "symbols":
  [...]}`. It writes `trace.json` into the run folder and adds `trace_jsonl`
  to `instances.json`. Points on a module that isn't loaded yet wait and
  resolve when it loads.
- **During a run:** `edenctl … trace arm '{"target": "…"}'`, then `trace
  read '{"after": "<last next>"}'`, `trace counters`, `trace list` and
  `trace disarm '{"id": "…"}'`. A row can do the same with a runner `call`
  step, and a hook with `ctx.call`.
- **Addresses:** `"target": "main+0x15d9a70"` or
  `"libtraining_rooms.nro!hook_entry"`. For symbol names, load the plugin's
  unstripped ELF (`symbols load <module> <elf>`, or `symbols` in
  `trace.json`); its build ID must match the loaded NRO. `modules list` shows
  what is loaded. An NRO loaded through the RO service has no file name, so
  it shows as `nro:<build-id>` until a matching ELF names it.
- **What a point records:** registers; `captures` with up to four nested
  pointer reads and a type (`[[x0+0x10]+8]` as `u32`, `c-string(32)`,
  `bytes`); a `condition` (`x1 == 3`, `[x0+0x30] != 0`, `thread == main`);
  `on_return` (pairs the return with its entry, and x0 is recorded); a
  `backtrace`; or `"mode": "counters"` for hit counts only. Each record has
  `frame` (vsync count), `thread_id`, `core_id` and module/symbol locations.
- **Use the stream as a gate:** a runner `log` gate on `trace_jsonl` (for
  example `"pattern": "\"point_id\":\"3\".*\"event\":\"return\""`) waits for
  the game to reach a function, with no screenshot and no plugin print.
- **Limits:** 1,024 records in memory; a hot point is rate-limited
  (default 1,000 records/s) and losses are counted (`loss` lines, `trace
  counters`), not hidden. Its overhead on FPS isn't measured yet, so keep
  heavy points out of timing and performance rows.
- **Not there yet:** data watchpoints, allocation accounting and hitch
  sampling (`unmapped_access: "fault"` is in the unmapped-stop builds; see
  "Read the results"). Unmapped-access log lines now
  carry a module/symbol and backtrace, but they are sampled, not the
  faulting instruction, so they don't replace the console crash check (see
  "Read the results").

### One-shot tracepoint (`tracepoint.*`)

Every build since `20261031-…` has the single-shot form; on older builds it
is the only one.

```text
edenctl --socket <run>/control.sock tracepoint arm 0x<addr> --register x0 --register x1 --register pc \
        --memory-register x1 --memory-offset 16 --memory-size 64 --timeout-ms 600000
edenctl --socket <run>/control.sock tracepoint status      # idle, armed, captured, expired or cancelled
edenctl --socket <run>/control.sock tracepoint cancel
```

- **What it captures:** the chosen registers (`x0`–`x30`, `sp`, `pc`,
  `pstate`) just before that instruction, plus up to 4,096 bytes of guest
  memory from `--memory-address 0x…` or `--memory-register xN
  [--memory-offset n]`. Then the game continues by itself. Guest code isn't
  patched.
- **Limits:**
  - one armed request at a time, and one hit per request;
  - a deadline of up to 10 minutes of wall time, cancelled when the game unloads;
  - an AArch64 guest on an x86-64 host, with the GDB stub off;
  - the address must be 4-byte aligned and mapped;
  - the buffer is what that CPU sees, not an atomic snapshot.
- **Where:** `edenctl.py` in the Eden build's `tools/`, documented in its
  `docs/GUEST_TRACEPOINT.md`. On Windows (the Ally) use the same JSON
  methods: `edenctl.ps1 -PipeName eden-control -Method tracepoint.arm
  -ParamsJson '{"address":"0x…","registers":["x0","pc"],"memory_register":"x1","memory_size":64,"timeout_ms":600000}'`.
- **How to plan it:**
  - Before the run, write the list: address, registers, memory, the in-game
    moment that reaches it, and what each answer decides.
  - The run's single driver arms them in order during a run you're doing
    anyway (one driver per instance).
  - Addresses come from the game image (`main + offset` in the current
    process), so read the module base from the run first.
- **Keep a diag build** only for what tracing can't see: allocation
  accounting, data watchpoints, or plugin state no pointer chain reaches
  from a hooked function. A separate trace boot is for what neither can
  capture, and the handoff says why.

## Keep matches short

A test match should last as long as the path under test needs and no
longer. The default Smash rules (3 stock, 7:00) make every run that has to
reach the results screen, a pop-up or a rematch wait for three KOs or the
clock, and a batch of ten pays that ten times.

- **Make one short ruleset in the test profile** and pick it by name every
  time: 1 stock, a 1:00 time limit, items off, stage hazards off (under the
  editor's collapsed "Advanced" row), FS meter off, Final Destination or
  Battlefield. Rulesets are save data, so a copy keeps it across runs; add it
  to the copy, never to profile `a`. In the ruleset list, X opens an
  Edit/Delete pop-up and A then opens the editor (Eden, 2026-10-30).
- **End it on purpose.** With one stock, `match.ps1`'s walk-off ends the
  match in one self-destruct instead of three, and the 1:00 limit ends a
  match nobody finishes.
- **Go long only when the test needs it,** and say why in the handoff: a
  dataset run that wants many events per match (ssbu-gnw-judge-log's
  free-play matches needed more Judges, and a level 9 CPU ended its 3-stock
  matches in 44 to 80 s anyway), or a check of behaviour late in a match.
- **Evidence:** the ruleset screenshot or the match length in the plugin's
  log (`session_end` frame count, or the detector's `frame=`).

## Read the results

- **Plugin logs:** under
  `gsp-visualizer-work/profiles/y/user/sdmc/ultimate/<plugin>/`, on the
  host, while the game runs.
- **Eden's console:** `gsp-visualizer-work/runs/e19/console.log`. Search it
  for `panic`, `abort` and `crash`, and for `Unmapped Read` / `Unmapped
  Write`. Eden returns 0 for a read through an unmapped guest address and
  keeps running where the console faults: on 2026-11-01 a group swap that had
  passed 878 Eden lanes with `HW.Memory … Unmapped Read32 @ 0x00000000000008`
  in the log crashed the Switch at that read. Any `Unmapped` line at an
  address below `0x1000`, or at any address inside the plugin's activity
  window, fails the lane. Attribute the others by timestamp against the
  plugin's own log lines before dismissing them; stock-game and emulator
  noise exists (repeated `Read64 @ 0x0` + `Read8 @ 0x38` pairs, for one).
- **A clean scan is not proof of no null read.** Eden doesn't log every
  unmapped read. On 2026-11-04 (lr-14t, build `6a0c80d2`; `d483c082` has the
  same logging code) a TrainingRooms RC8 load `ldr x8,[x0,#0x20]` ran
  with `x0=0x1`, read address `0x21`, got 0, and the full console had no
  `HW.Memory`/`Unmapped` line; the Switch would fault there. A `0 Unmapped`
  scan means only that nothing was logged. For any pointer the plugin gets
  from a native call or reads out of game memory, check the type the game
  returns (its bytes; a `cset w0` ends a bool, not a pointer) and, on a run
  already happening, put a `tracepoint` on the load to see the address it
  uses. On builds before `20261104-f916cf4b8c68`, null-dereference safety
  needs that review plus hardware, not the log.
- **From `20261104-f916cf4b8c68` (unmapped-stop) on,** with a trace config
  (`unmapped_access: "log"`), every guest unmapped data access prints a line
  with its exact PC and module (the first 16, then power-of-two totals), and
  `edenctl call trace.unmapped_access '{}'` returns `total`/`emitted`/
  `suppressed`. A `total` of 0 is proof for the paths the run exercised; save
  the receipt. `"fault"` stops the guest at the first access anywhere (the
  stock game's own reads included; builds whose `GUEST_TRACEPOINT.md`
  documents a `modules` list, such as `20261107-656ca2fcd596-…` and later,
  can limit it to accesses from named modules), so use it only to get
  full registers for an access the log already found. The lifecycle accepts
  `log` and `off`.
- **The run's end state:** `run.json` and `memory.peak` in the same folder.
- **Timestamps:** compare them as UTC (`[DateTimeOffset]::Parse(…)`). In
  PowerShell, `[DateTime]'…Z'` converts to local time.

## Down

`eden_test.py down` refuses while this run's runner is active; end the runner first or use `--force` when it must
be stopped anyway. Safety watchers that Down during a row must pass `--force`; forced runner PIDs are recorded.

```text
pwsh -File tools/eden-solo/solo.ps1 -Action Down -Label e19
```

Stops Eden, the display and the GPU lock, then writes `RELEASED:`. Always run
it, even after a failed run. The profile is kept.

With `tools/eden-lifecycle`, `lifecycle.py down config.json --execute` does
the same for its own runs. It also restores the profile, verifies it
separately, and releases only when both pass. Eden's `game.stop` rarely
finishes within its 30 s cap: on 2026-11-03 it timed out on lr-02 to lr-05
and pkg4's pair. The journal retains that under `stop_errors`; successful
bounded cleanup can still restore/verify/release, but does not establish
graceful shutdown or waive a fatal console tail. Non-empty `cleanup_failures`
or unequal verification mean cleanup failure. If the ledger is unreachable
after local cleanup, Down reports `release_pending` and keeps the claim for
retry instead of reporting a cleanup failure. Linux starts a bounded settle
unit only for a retryable path diagnosis with confirmed healthy target facts; target distress stops retries, and
the Ally does not start a unit. `RELEASE-PENDING.md`
records each attempt and an optional `notify` posts its status. Run
`lifecycle.py settle config.json --execute` or
Down again to complete the release. Ally Up does not settle pending records;
repeat Down on the Ally. Pending releases are not pruned.

**A clean Down prunes the run's copies** (2026-11-09): the files the run wrote go to `out/post-run-<key>/` (`eden_test.py down`;
`lifecycle.py down` alone puts them in `<state_dir>/evidence/` unless given `--evidence-dir`), then
`work/`, `state/snapshot-*` and `state/post-run-*` are deleted, with the bytes in RESULTS.md's `Prune:` line;
`--keep-state` keeps them, only when asked. Up refuses below 60 GB free (`disk_floor_bytes`; it was 40 GB).

**`eden_test.py down` also cleans up what the run no longer needs** (2026-11-25), unless another run may need it:

- **What goes:** `work/` and the state snapshots (the lifecycle's prune, as above), the run's stage copy
  `_eden-test/stage/<label>/` with whatever was put into it, and each raw recording `out/<row>/*.capture.gif`
  whose own row receipt names it and a published clip that is there with the recorded sha256.
- **What stays:** `out/`, the pruned `state/` (journal, logs, `run.json`, `memory.peak`), `inputs/`, `rows/`, the
  reports, and everything outside the run: shared `_` packages, the host's `base.json`, the target cache,
  `eden-assets`, the games.
- **Checked before anything is pruned:** Down first stops Eden and releases the claim with the lifecycle's own
  `--keep-state`. A copy is then kept when another run's `config.json`, `config.after-up.*.json` or
  `state/lifecycle.json`, the shared base, or a base in another label's stage folder names it, something under
  it or a folder above it; when `~/eden-runs/.keep` lists the label or the path; when a process uses it; or when
  the ledger has an open claim that is not matched to a run folder on this host. A file, folder, ledger or
  process that cannot be read keeps everything. Down does not follow a linked sibling run or another
  label's linked stage folder: its pins are unknown, so it blocks pruning. Down checks again before
  removing each raw capture and the stage copy.
  Only when nothing is kept does a second lifecycle Down prune.
- **After a kept copy or a failed prune** nothing else is removed: Down has to run again, from the same folders.
- **The stage copy goes last,** because a remote Down runs from `stage/<label>/tools`.
- **The receipt** is `out/down-cleanup.json` (each path removed with its bytes, each path kept with its reason),
  with one `Cleanup:` line in RESULTS.md. `film.py` MP4s are row files
  (`<name>-1080p-capture.mp4`) and can be large. `collect --films` copies them.
  `film.py` refuses desktop capture. Clean up historical desktop recordings
  separately.
  Yoga run `v5s-y55` recorded removal of its work, snapshots and stage copy in
  `out/down-cleanup.json`. Raw-capture pruning is covered by `test_eden_test.py`.

**AppImage backing processes must outlive Eden's main process.** lr-09's
group-wide SIGTERM removed its FUSE mount while Eden still ran, producing
main-process SIGBUS and a LAN helper Go fault. Shared lifecycle guest units
now use/read back `KillMode=mixed` (initial SIGTERM to main only). Down also
orders the fallback explicitly: identity-checked pidfd SIGTERM to the unit's
owned MainPID, bounded wait, main-only SIGKILL if needed, then confirmation
that this main identity is gone **before** stopping/killing remaining cgroup
members, including FUSE. This works with older journals too; never stop a
backing process first just because its PID sorts earlier. An ambiguous or
surviving main identity retains the claim and blocks group stop/restore.
Full owned-PID absence still precedes restore, separate verify and release.
Keep the native unit/mount timeline and console: no SIGBUS/panic/fatal failure
is dismissed as the expected CLI timeout. The ordering fix was offline-tested
first; Linux Downs have run it live since 2026-11-03 22:52Z (the first record is
the Surface's `p4x-state-01`; `pp-settle-1` on 2026-11-09 is another): the
`forced-stop` record in their state's `actions.jsonl` has `main_pid_stopped` and
`main_stop_signals`.

## Queue runs

`Up` stops when the host is busy. Don't keep checking by hand: start a
runner in the background that waits, then runs.
`tools/eden-pair/examples/queued-run.ps1` (elite-rematch run e26) does this:

- **Wait:** it checks every 10 s, up to a deadline, until three things are
  true: no other owner holds an open claim, no Eden runs on the host, and
  MemAvailable is at least 10 GiB.
- **Claim:** if another owner claims first, `Up` fails with `active claim`;
  the runner goes back to waiting instead of stopping.
- **Run:** route, test, logs, then always `Down`. Put several runs in a list,
  each with its own Up, test and Down.
- **Retry instead of counting a failed run.** Give each run a precondition
  the plugin's own log must show soon after the match starts, and abort
  when it doesn't: ssbu-gnw-judge-log's runner waits 30 s for its
  `gamewatch session=` line and exits 2 without it, so a wrong fighter pick
  costs 30 s rather than a match. The batch then runs again under the next
  label until the wanted number of runs succeeded, with a cap on tries and
  one line per start and end. `tools/eden-solo/examples/retry-batch.ps1` is
  that loop (ssbu-gnw-judge-log's `eden/batch-g40.log`: 9 successful runs in
  10 tries).
- **Start it** with the usual memory and time guard, in the background, with
  a `timeout` longer than the deadline, and write its output to a file.

## Two instances (online)

- **Same PC:** `pair.ps1` runs instances A (profile `y`, display `:68`) and B
  (profile `s`, display `:69`). Both carry the tile cursor. Both use the
  rating runtime and TLS, so they can only pair with each other.
- **Surface and Yoga:** `tools/eden-pair/` (elite-rematch's copies) uses
  instance `s` on the Surface, with its socket forwarded, and `y` on the
  Yoga. `drive.py <eNN> <s|y> …` takes `gv.py`'s `shot`, `press`, `stick`,
  `call` and `keepalive`.
- **A won match:** `match.ps1 -Winner eA -Loser eB` has the loser walk off
  the stage repeatedly while the winner holds still.
