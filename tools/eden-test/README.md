# Run a test packet on Eden

A packet is a directory containing `rows.json` and its hooks, fixtures and references. The runner makes a private game profile, drives the rows and keeps a receipt for each attempt. Start with one offline Training packet.

## What you need

| Bring | Check before starting |
| --- | --- |
| Eden and game | Use the packet author’s control-enabled Eden build. Film rows also require its native MP4 recorder. Provision a working profile with your own keys, firmware, Smash Ultimate and the required update. TrainingRooms targets 13.0.5. |
| Plugins and rows | Get the packet and matching plugin and bridge builds from its author. Keep the target source commits available to the packet gate. The files in [example](example/) illustrate row syntax. A runnable packet also needs its target pins and setup plan. |
| Full lineup | Supply a stamped snapshot of your own plugins, mods and ARCropolis configuration. To create one from an already accessible SD backup, use the command below. Use the timestamped directory it produces as `STAMP`. |
| Linux machine | Use Linux with `/usr/bin/python3`, Pillow importable in isolated mode, Git, a user systemd session, an X display available to the user service, 10 GiB available memory for the first instance and 60 GB free disk. Film packets also need FFmpeg and ffprobe. |
| Windows executor | The demonstrated setup uses an interactive Windows machine **and a Linux controller** for the ledger and SSH relay. A Windows-only Eden lifecycle is unverified. The executor needs a logged-in desktop and SHA-256 pins for its Python, Job and control helpers. See the [host comparison](../../docs/EDEN.md#hosts-are-interchangeable-2026-11-27). |

Run the Linux commands **on the machine with Eden, the game files and the packet**, from the root of your playbook checkout. If you connect by SSH, open a shell on that machine first. Replace uppercase arguments with your paths or values.

```text
python3 -I -B tools/eden-test/card_lineup_snapshot.py --card-root SD_BACKUP --output-root SNAPSHOTS
```

## Prepare your first Linux run

1. Copy [`tools/eden-lifecycle/linux-base.example.json`](../eden-lifecycle/linux-base.example.json) to `RUNS_ROOT/_eden-test/base.json`. The runner discovers the local host from that file. The [built-in paths and IDs](#current-runner-limits) below apply even on a private machine.
2. Set `host` to a Linux profile ID and `hostname` to your machine’s actual kernel hostname. Choose an X display you control. Set `owner` to `<Engine> <session>/<stream>`, for example `OpenCode local/hitbox`. Use OpenCode, Codex, Claude or Cursor, with no spaces in the session/stream. The `--owner` option overrides the config for one run.
3. Replace every example path and hash. Use absolute paths and the lowercase SHA-256 of the actual file. The source profile contains `user/config/qt-config.ini` and the game’s working Skyline setup. Point the update pin at your own verified 13.0.5 update file. For bridge rows, pin the matching bridge and a small UTF-8 file containing `0` and a newline for per-run port allocation. Match the instance key to the packet and include the settings, Skyline loader and log sources its rows need.
4. Stage the full lineup with a fresh label. Use the same profile ID for `PROFILE_ID` and `host`. Preparation writes host files, checks the packet and runs preflight before any game launch.

```text
python3 -I -B tools/eden-test/eden_test.py go --prepare --no-lobby --host PROFILE_ID --owner "Codex local/first" --label first --nro PLUGIN.nro --card-lineup STAMP --rows PACKET
```

`RUN` below is the **Prepared** directory printed by that command. For your first run, use the three phases individually so you can see where a failure occurs.

```text
python3 -I -B tools/eden-test/eden_test.py up RUN
python3 -I -B tools/eden-test/eden_test.py run RUN
python3 -I -B tools/eden-test/eden_test.py down RUN
```

## One command per batch

Once the base is set up, use a fresh label for each batch. This command stages the lineup, boots, runs the packet and closes Eden.

```text
python3 -I -B tools/eden-test/eden_test.py go --down --no-lobby --host PROFILE_ID --owner "Codex local/batch" --label batch --nro PLUGIN.nro --card-lineup STAMP --rows PACKET
```

For a release trace, declare the matching release ELF and module-relative trace points in the private lifecycle configuration passed to `--from`.
For an offline Training release trace, save and read back `core.lan_online=false`, `core.volume=0` and `core.use_gdbstub=false` before loading.
Check that the lifecycle published `trace_jsonl` in the instance metadata and that `trace.list` contains the requested IDs. The bridge uses that path at entry.

For `all`, use a prepared config with a verified lineup. Keep its pinned inputs and lineup manifest in durable storage (an underscore-prefixed directory under the runs root is allowed). Update paths such as `card_lineup.asset_manifest` when you move them. The base template alone has no staged lineup.

Check `staged_targets` in `CONFIG.json`. If it is nonempty, **stage every packet target before `all`**. Repeat the first command with the plugin, bridge and any extra source commits in the packet. Each must appear in the list as a full 40-character commit. Use the same label for staging and this batch. If this machine has no cached copy, supply the packet author’s Git pack with `--pack TARGET.pack`. With no required staged targets, the gate can use the packet’s local source checkouts.

```text
python3 -I -B tools/eden-test/eden_test.py stage-target --commit PLUGIN_COMMIT --label second
python3 -I -B tools/eden-test/eden_test.py all --from CONFIG.json --label second --owner "OpenCode local/hitbox" --rows PACKET
```

Once the run directory exists, its label is used, even if the dry run fails before Eden opens. Fix the reported issue, choose a fresh label and stage again for that label if required. A missing `--from` file is detected before directory creation.

**To run a shared family on Eden**, use the `all` command above with `PACKET` set to the directory containing that family’s materialized `rows.json`. Choose a fresh label each time. When the packet declares file changes, Eden snapshots its private profile before the first row and restores it at Down. Use `--fixture-session FIXTURE_DIR` to select a prepared checkout for the session.

Each row’s entry states the claim and what to look for. If a receipt says `RAN-UNVERIFIED` and requests a picture grade, the person or assistant running the packet checks the named film or still and records the observation with `record-read`. Leave inconclusive evidence pending. [All eight families and how to record a grade](../../docs/CONSOLE-ROWS.md) · [Practice and roster grading cues](../../docs/PRACTICE-ROW-STATUS.md)

For the same config, `new` prepares only. Use the printed run path for `check` and the three phases above.

```text
python3 -I -B tools/eden-test/eden_test.py new --from CONFIG.json --label third --rows PACKET
python3 -I -B tools/eden-test/eden_test.py check RUN
```

## Testing a published plugin in Eden

For a published binary, set `target` in `rows.json` to the release identity and SHA-256 of each plugin file. For example:

```json
{
  "target": {
    "kind": "external-release",
    "name": "Example Plugin",
    "version": "v1.0",
    "source": "https://example.org/releases/v1.0",
    "files": {
      "example.nro": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
    }
  }
}
```

Use the release URL as provenance and supply the files through the run's existing plugin lineup. Each Eden instance must stage every listed filename with the declared SHA-256. The gate hashes the actual files before Up. The release needs neither a source checkout nor `stage-target`. Preflight, receipts and the report identify it as **external release, pinned by digest: Example Plugin v1.0**. The existing host, lineup, recording and cleanup requirements still apply.

The Switch backend refuses this target kind. For a project build, omit `kind` or specify `"kind": "build"` and provide the usual source commit and NRO pin. A feature run requires a target.

## Read the result

### Preflight messages

| Preflight message | How to read it |
| --- | --- |
| `OK ledger: no blocking claim` | The ledger check found no conflicting claim. This check is read-only. Up records your claim and Down releases it. The config’s `ledger` is the ledger path. If `ledger_ssh` is set, that path is on the SSH host. Create an empty writable file for a new private ledger. An unreadable ledger fails the check. |
| `OK playbook commit: not declared` | The optional `playbook` pin is absent. Set its `root` and `commit` to verify a specific checkout. Packet target pins are checked separately. |
| `Instance … set core.volume=0 and saved it` | Up verifies both the live value and the saved profile before game load. Find the read-backs for each instance in `lifecycle-up.log`. |

### Run files

| File | What it tells you |
| --- | --- |
| `dry-run.log`, `lifecycle-up.log` | Packet or launch refusal. Correct the reported input, pin, display or claim before continuing. |
| `out/<row-id>.json`, `out/summary.json` | The row’s evidence and verdict, and which rows are still unrun. Check the film for picture-only claims. |
| `RESULTS.md`, `out/down-cleanup.json` | Run summary after Down and which files were pruned or retained. Review any pending ledger release. |

A tool error such as a missing fixture fails the row. Eden can continue when the game is still running and the packet can recover to and verify the next row’s starting state. Without a recovery route, Eden writes `out/STOP-INPUT` and leaves the remaining rows unrun. Read the failed row’s receipt before grading its gameplay. After Up succeeds, `all` calls Down even if the row phase fails. For a split run, run Down yourself.

### Eden exit codes

| Eden exit | Meaning |
| --- | --- |
| 0 | The row phase completed successfully. |
| 1 | Setup or a lifecycle step failed. Read the error and any log it names. |
| 2 | Run stopped, or the command arguments were invalid. |
| 3 | A row or tool failed. Check its receipt before diagnosing gameplay. |
| 4 | A verdict needs review. |
| 5 | The runner stopped early after repeated failures with a probable shared cause. |

## Current runner limits

- The runner uses fixed Linux and Windows runs roots and built-in profile IDs. See the [required paths and IDs](SITE-NOTES.md#fixed-runs-roots-and-profile-ids) before setting up your host. The profile ID selects lifecycle defaults independently of your hostname.
- A complete run on an independently provisioned machine remains unverified.

[Operator site notes](SITE-NOTES.md) cover the original machines, private paths, remote staging and incident history.

## Switch using the same lifecycle

Select the Switch backend for a prepared physical rig. [Console setup and commands](../../docs/CONSOLE-TESTING.md)
