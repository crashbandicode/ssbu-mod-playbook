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

Run commands from the playbook root. Replace uppercase arguments with your own paths or values.

```text
python3 -I -B tools/eden-test/card_lineup_snapshot.py --card-root SD_BACKUP --output-root SNAPSHOTS
```

## Prepare your first Linux run

1. On a machine you administer, copy the [example base](../eden-lifecycle/linux-base.example.json) to `RUNS_ROOT/_eden-test/base.json`. The runner discovers the local host from that file. The [built-in paths and IDs](#current-runner-limits) below apply even on a private machine.
2. Set `host` to a Linux profile ID and `hostname` to your machine’s actual kernel hostname. Create your own writable ledger file at `ledger` (an empty file is sufficient for a new private host). Select an existing X display you control.
3. Replace every example path and hash. Use absolute paths and the lowercase SHA-256 of the actual file. The source profile contains `user/config/qt-config.ini` and the game’s working Skyline setup. Point the update pin at your own verified 13.0.5 update file. For bridge rows, pin the matching bridge and a small UTF-8 file containing `0` and a newline for per-run port allocation. Match the instance key to the packet and include the settings, Skyline loader and log sources its rows need.
4. Stage the full lineup with a fresh label. Use the same profile ID for `PROFILE_ID` and `host`. The example uses a private ownership label accepted by the runner. Preparation writes host files, checks the packet and runs preflight before any game launch.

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

If you already have a reusable config with a verified lineup, `all` does the whole lifecycle. Keep the config, lineup manifest and all its pinned inputs in durable storage. To reuse a prepared config, copy its inputs to a permanent directory (under the runs root use an underscore-prefixed directory), update the paths including `card_lineup.asset_manifest`, and keep their hashes. A bare host base has no staged lineup.

```text
python3 -I -B tools/eden-test/eden_test.py all --from CONFIG.json --label second --rows PACKET
```

**To run a shared family on Eden**, use the `all` command above with `PACKET` set to the directory containing that family’s materialized `rows.json`. Choose a fresh label each time. When the packet declares file changes, Eden snapshots its private profile before the first row and restores it at Down. Use `--fixture-session FIXTURE_DIR` to select a prepared checkout for the session.

Each row’s entry states the claim and what to look for. If a receipt says `RAN-UNVERIFIED` and requests a picture grade, the person or assistant running the packet checks the named film or still and records the observation with `record-read`. Leave inconclusive evidence pending. [All eight families and how to record a grade](../../docs/CONSOLE-ROWS.md) · [Practice and roster grading cues](../../docs/PRACTICE-ROW-STATUS.md)

For the same config, `new` prepares only. Use the printed run path for `check` and the three phases above.

```text
python3 -I -B tools/eden-test/eden_test.py new --from CONFIG.json --label third --rows PACKET
python3 -I -B tools/eden-test/eden_test.py check RUN
```

## Read the result

| Where to look | What it tells you |
| --- | --- |
| `dry-run.log`, `lifecycle-up.log` | Packet or launch refusal. Correct the reported input, pin, display or claim before continuing. |
| `REPORT.md`, `out/` | Per-row verdicts, observations and film. A failed or unrun row is visible here even if teardown succeeds. Check the film yourself for picture-only claims. |
| `RESULTS.md`, `out/down-cleanup.json` | Run summary after Down and which files were pruned or retained. Review any pending ledger release. |

You supply the private inputs, choose a packet whose starting state you can reproduce, and inspect failed rows and visual claims. Finish with Down after a split run. Keep the evidence when a run stops unexpectedly.

## Current runner limits

- The runner uses fixed Linux and Windows runs roots and built-in profile IDs. See the [required paths and IDs](SITE-NOTES.md#fixed-runs-roots-and-profile-ids) before setting up your host. The profile ID selects lifecycle defaults independently of your hostname.
- Use a ledger owner in the form `<Engine> <session>/<stream>`. The accepted engines are OpenCode, Codex, Claude and Cursor. Keep the session and stream together without spaces.
- A complete run on an independently provisioned machine remains unverified.

[Operator site notes](SITE-NOTES.md) cover the original machines, private paths, remote staging and incident history.

## Switch using the same lifecycle

Select the Switch backend for a prepared physical rig. [Console setup and commands](../../docs/CONSOLE-TESTING.md)
