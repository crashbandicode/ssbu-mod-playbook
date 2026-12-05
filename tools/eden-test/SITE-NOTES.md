# Operator site notes for Eden test hosts

These are the operator’s commands, host records and historical procedures. For your own machine, start with [Run a test packet on Eden](README.md).

On the operator’s Linux setup, the Yoga procedure updates the host checkout by fast-forward and copies the packet there before running through SSH.

From another box, use `/home/intpa/eden-runs/_eden-test/hosts.json` or add `--ssh`:
`/usr/bin/python3 -I -B tools/eden-test/eden_test.py go --host yoga --label my-run --owner "Claude devin-<lane>/my-run" --nro /path/libtraining_rooms.nro --elf /path/libtraining_rooms.so --trace-point libtraining_rooms.nro!edge_juggle_attempt --trace-point libtraining_rooms.nro!planner_chose --rows tools/eden-test/example`

## Fixed runs roots and profile IDs

| Executor | Runs root | Profile IDs |
| --- | --- | --- |
| Linux | `/home/intpa/eden-runs` | `surface` (default Linux settings), `yoga`, `xps` (changes render resolution) |
| Windows | `C:/home/intpa/eden-runs` | `ally` |

Provision the listed runs root for your account. Use the chosen ID in both `host` and `go --host`, and your own machine name in `hostname`.

## Switch using the same lifecycle

Use `eden_test.py --backend switch` with the existing `new`, `up`, `run`,
`down` and `all` subcommands. `new --from RIG.json --label LABEL` prepares the
session and runs its offline gates. `up RUN` takes the operator’s handed-over
rig and admits the game. `run RUN` executes the session’s shared rows.
`down RUN` completes checkout. `all` combines those steps from a new session.
`check RUN` revalidates the prepared packet offline. `pace RUN` shows recorded
row progress per packet. Eden’s hand-input and process-cap counters are
specific to Eden.
The private rig config selects the packets and their starting fixtures.
[Full physical setup and command examples](../../docs/CONSOLE-TESTING.md)

## A Windows host (the Ally)

2026-11-27. Use the same `go` command with `--host ally --ssh intpa@dreamland-ally
--no-lobby`. Its base is `C:\home\intpa\eden-runs\_eden-test\base.json`.
Follow-ups go through `eden_test.py remote --host ally --label <label>
run|report|down|fly` from the controller. See
[Hosts are interchangeable](../../docs/EDEN.md#hosts-are-interchangeable-2026-11-27).

For an authorized local-wireless host, replace `--no-lobby` with
`--local-wireless-host offline --network-interface Wi-Fi` and supply the actual
instance key and Wi-Fi alias for that run. See the [Windows lifecycle](../eden-lifecycle/README.md)
for its private-profile firewall admission and cleanup receipts.

## Prepared and detached runs

2026-11-27:

- `--prepare`: stage and check without Up.
- `fly`: continue a prepared run.
- `--down`: Down after the rows, pass or fail.
- `--detach`: run the controller as a user unit.
- `peek`: show its status and log tail.
- `stop`: request the runner stop.
- `collect`: copy the run's evidence, optionally with films.

Use `tr-yoga` for the Yoga SSH host and `ledger_ssh`. Yoga DNS returns its
Wi-Fi address first; that path lost up to 36% of packets on 2026-11-24 and
logins stalled before authentication. Yoga Wi-Fi was switched off at 02:57Z
on 2026-11-24; DNS may still answer old Wi-Fi addresses and wired IPv4
`192.168.0.166` is not in DNS. The Claw alias must not be used for TR runs.
The external `/home/intpa/eden-runs/_eden-test/hosts.json` must have
`"yoga": "tr-yoga"`; this repository does not change that file.

On the Eden host, run the same command with its local host name:
`/usr/bin/python3 -I -B tools/eden-test/eden_test.py go --host yoga --label my-run --owner "Claude devin-<lane>/my-run" --nro /path/libtraining_rooms.nro --elf /path/libtraining_rooms.so --trace-point libtraining_rooms.nro!edge_juggle_attempt --trace-point libtraining_rooms.nro!planner_chose --rows tools/eden-test/example`
By default, `go` stages the newest complete stamped lineup. It contains
`plugins/` with `SHA256SUMS.txt`, every regular file under `ultimate/mods/`,
the entire `ultimate/arcropolis/config/` store (including extensionless fields),
ARCropolis TOMLs outside logs, cache and `resources/`, and regular files under
`ultimate/arcropolis/resources/` outside its logs and cache. The `resources/`
subtree belongs only to the resource rule. Generated cache and logs are not
staged. `CARD-SHA256SUMS.txt` verifies the assets. The
read-only snapshot command for the next card mount is:

```text
/usr/bin/python3 -I -B tools/eden-test/card_lineup_snapshot.py --card-root '/run/media/intpa/SWITCH SD'
```

It writes `artifacts/phase23/card-lineup/<YYYYMMDD-HHMMZ>/`, leaves the card
unchanged, and hard-links byte-identical payload files from earlier stamps.
The newest stamp is the default. Each `--nro` replaces the card plugin of the
same name; a new name is added. Base plugins not on the card, including the
bridge, are added; card plugins supersede matching base pins. The run's
`inputs/card-lineup/` links identical files through a host-local content cache
shared across runs. The stamp and cache stay read-only. Lifecycle hard-links
plugin NROs into each private SD, but copies all pinned files under
`user/sdmc/ultimate/` into writable, run-private files because Eden opens SD
files read-write. This includes mods, ARCropolis config and resources.
Cross-volume or unsupported plugin links use a verified copy. TR settings/saves,
logs and caches also stay private. `config.json` records the stamp, manifest
hashes, verified counts and payload size; `REPORT.md` also reports actual
linked/copied pin bytes from the prepared profiles.

Use `--card-lineup <dir>` for another full stamped lineup. Until the first full
snapshot is created at the next operator card mount, an explicit
`--plugins-only-interim` allows the newest stamped plugins-only snapshot. It is
refused as soon as any stamped full-snapshot tree or `CARD-SHA256SUMS.txt`
exists, even if an older plugin-only stamp remains. This mode records
`card_snapshot: plugins-only (awaiting first full snapshot)` in `config.json`
and `REPORT.md`; there is no implicit fallback. `--no-card-lineup` remains
refused. Start interim runs from the workspace controller; for a remotely
prepared run, use `remote ... up` or `remote ... fly`. The host asks the
controller to recheck its snapshot directory at Up and refuses without a reply.
The receipt is in `config.json` (`card_lineup`, `staged_plugins`,
`superseded_base_pins`) and `REPORT.md`.
`go` and `up` need a `target` in the rows; see [Packet gate](../../docs/MACROS.md#packet-gate).
`run` checks packet admission before it moves `STOP-INPUT` or earlier row evidence aside.
On an Eden host the workspace default folder does not exist, so `go` needs
`--card-lineup <dir>`; SSH dispatch rsyncs into a persistent stamp identified by
both manifests, not a fresh multi-GB transfer folder for each run.
Remote `go` also packs each named target commit without modifying its producer
repository and stages a read-only checkout under the run's owned stage path.
Transport failures in staging, remote go and result/report transfers are
diagnosed once, with a local receipt under `RUNS/_eden-test/ssh-diag/<label>/`;
the failed operation is not replayed. A lost remote-go connection may leave
the run active: check the host before starting another.
Hosts keep a commit-addressed cache; subsequent runs hardlink the checkout
instead of transferring it again. The packet itself is unchanged; the run
config records the commits that must be gated from staged trees. A run made
with `new --from` a remote run's config retains that requirement: for each
commit, first run `eden_test.py stage-target --commit SHA --label NEW_LABEL`
on the host, using the shipped tool from the original run. A cached target
stages in seconds. Once a run
no longer needs its target trees, run this on that host, replacing `LABEL`
with the run label; it removes the run's trees but retains the cache:
`/usr/bin/python3 -I -B /home/intpa/eden-runs/_eden-test/stage/LABEL/tools/eden-test/eden_test.py unstage-targets --label LABEL`.
Each Linux host needs `/home/intpa/eden-runs/_eden-test/base.json`; Yoga and XPS have one.
A remote go uses that shared base unless `--from` names another one. `--from` is then a path on the host, a `.json`
file directly in the run's own stage folder `/home/intpa/eden-runs/_eden-test/stage/<label>/`; it is forwarded, and a
local file is never copied there. The host refuses a base that is missing, is for another host, is a symlink, or
pins another Eden AppImage than its shared base does, and starts nothing. A base without a `trace` section needs no
`--elf` and no trace points: use one for a stub-on run on a host whose shared base is a trace base. The shared base
is only read. Which machine a go runs on comes from that machine's own shared base: when it names the `--host`,
the go runs there with any local `--from`; when it names another host, the go is sent over ssh (`--ssh` or
`hosts.json`) and a local file given as `--from` is neither opened nor copied. With no ssh name, or with a
`hosts.json` or shared base that cannot be read, go stops and starts nothing. A machine without a shared base is
not a host: there go needs an ssh name, whatever `--from` names. A local copy of a host's base never makes a
machine that host.
Each operator host maintains its own `base.json`. A [neutral base example](../eden-lifecycle/linux-base.example.json) is available for other installations. Add `"notify": {"file": "/home/intpa/eden-run-notify/NOTIFY.md",
"to": "tr-primary-2"}` to that base, without an `ssh` key. Notifications
append to this file locally on the run host; the coordinator's Surface
monitor relays new lines to the inbox. On the Ally use the run user's
Windows profile path instead: `C:\Users\intpa\eden-run-notify\NOTIFY.md`
for the `intpa` user.
Each run gets its own bridge port and its own X display (when the base has a display helper; otherwise the base's display is kept).
The base names the host's network interface ("network_interface"); go refuses when that interface is missing, down, loopback or has no IPv4 address, unless --no-lobby. Override with `--network-interface <name>`.
Boot rows call routes:host_network (never set core.network_interface to "lo": Eden does not list loopback, so the game has no network and cannot open a local wireless room).
Lobby rows: load and bring the bridge up first, then routes:frontend_room in its own row, then routes:to_main, routes:bridge_alive, and routes:wireless_room. The block creates a Local Wireless room and reaches its waiting room as host; it requires a connected frontend room and the main menu. A frontend room hosted BEFORE load makes the bridge unreachable (Eden routes every game socket through the room).
TrainingRooms lobby practice needs `lobby_practice` On before the room: the go base `practice-settings.json` stores it Off, and the bridge refuses a settings write inside the room (`req set result=refused reason=scene`); set it in Training with `routes:tr_settings` first.
`wireless_room` uses the flown 9-frame recipes from stage select onward; its L3+Up chord waits for `tile.cursor` screen `css` with `p1.token` held, then places whichever fighter it lands on (Simon, tile 66, in `tss-lobby-17060a5e-3`); the route was proven for a host with one member only.
In `tss-lobby-17060a5e-2`, hosting left `ssbu.ui` at `screen=unknown` and `observation.active=no`; `to_main` restored it.
go refuses rows that set core.network_interface to anything but the run's checked interface; load_game checks it again just before loading.
A run with --no-lobby on a host without a usable interface must not call host_network.

What it does:
1. Copies and pins the NROs and rows.
2. Selects a free bridge port for this run.
3. Checks the source profile for the trace stub rule.
4. Starts Eden with deferred game load.
5. Runs the rows and writes the report.
6. Leaves Eden up after Up succeeds, whether the rows pass or fail.

Read the printed `REPORT.md` for PASS, FAIL and NOT RUN.
`PASS with N stalls` means the row passed after N inputs or steps had to be recovered.
Machine counts still count the row as PASS.
Each stall event is counted once, including copies in nested receipts and the JSONL log.
Stall totals count passed rows only.
`go` exits 0 only when every row passed, and 3 otherwise.
Rows continue after a failure; a row whose recovery fails is FAILED without running.
Rerun one row: `eden_test.py run /home/intpa/eden-runs/my-run --rows r02a`.
Refresh the report: `eden_test.py report /home/intpa/eden-runs/my-run`.
Down: `eden_test.py down /home/intpa/eden-runs/my-run` (also printed in the report).
Down refuses while this run's runner is active; end it first or pass `--force` (also for safety watchers).
A clean Down removes the run's `work/`, state snapshots, its stage copy `_eden-test/stage/<label>/` and the raw
recordings its own row receipts bind to a verified published clip. It keeps `out/`, the pruned `state/` and
anything another run may need, and lists what it kept, with the reason, in `out/down-cleanup.json` and the
`Cleanup:` line of RESULTS.md ([EDEN](../../docs/EDEN.md), "Down"). After it, the staged copy of this tool is
gone: run `report` and later commands from a playbook clone.
If local cleanup succeeds while the ledger is unreachable, Down succeeds and
reports the pending receipt's last line and the settle unit, if started. The claim stays open until
settlement; running Down again completes settlement when the ledger returns.
Park in Training for review; if no verdict arrives within 20 minutes, Down and say so.
Old runs with recovery files directly in row folders cannot distinguish them from row output.

For drill tracing, supply `--elf /path/libtraining_rooms.so` and both trace points:
`--trace-point libtraining_rooms.nro!edge_juggle_attempt --trace-point libtraining_rooms.nro!planner_chose`
The bridge base enables trace, so it requires the matching ELF and at least one trace point.
The bridge lineup is a TRACE run: the stub is off so tracing is ready before game load.
