# ssbu-mod-playbook

How the Smash Ultimate 13.0.5 Skyline plugins in this workspace get built,
tested in Eden and installed, written down for the next agent. Dated
2026-10-31. Paths, hosts and displays are this workspace's: the Yoga
(`/home/intpa`), the Surface, the XPS and the Ally run Eden, and the Switch
is plugged into the Surface (`dreamland-surface.lan`) over USB.

| Doc | Read it to |
| --- | --- |
| [DIGEST](docs/DIGEST.md) | start here: the rules that always apply, the sections to read for your task, and the steps before done |
| [WORKFLOW](docs/WORKFLOW.md) | take a plugin from its first commit to the Switch card |
| [EDEN](docs/EDEN.md) | bring up one isolated Eden instance and drive it |
| [CONSOLE-TESTING](docs/CONSOLE-TESTING.md) | configure your own rig and run the shared tests on a physical Switch |
| [MACROS](docs/MACROS.md) | drive routes: macro segments with checks between, scripted routes, recording and editing Eden macros |
| [TILE-CURSOR](docs/TILE-CURSOR.md) | land on an exact fighter or stage |
| [ROUTES](docs/ROUTES.md) | reuse the shared setup blocks: boot, main menu, stage and fighter by name, chords, fixtures, pairs |
| [GIFS](docs/GIFS.md) | make documentation MP4s, GIF image previews and evidence clips |
| [HOOK-SHARING](docs/HOOK-SHARING.md) | keep two plugins working when they hook the same place |
| [CHECKLIST](docs/CHECKLIST.md) | prove the work is done: mandatory, conditional and example items, and the report |
| [HARNESS-LESSONS](docs/HARNESS-LESSONS.md) | test economy (what to test, how fast, the skip rule), then known failed-run causes: verify-first rules, input macros, rows that inherit state, two-PC rooms, writing briefs |

HOOK-SHARING is a 2026-10-31 copy of `/home/intpa/SKYLINE-HOOK-SHARING.md`, with its ARCropolis row corrected on 2026-11-13.
`tools/` has the scripts these docs use, copied as they ran or written here
(sources and hashes: [tools/PROVENANCE.md](tools/PROVENANCE.md)).

## Skill and checklist

`skills/ssbu-mod-playbook/SKILL.md` is a thin skill that orders the read of
this playbook, a checklist built from [CHECKLIST](docs/CHECKLIST.md) and
`tools/check/compliance.py` before completion. The read order is:

1. Pull the clone and record the playbook commit in the project’s handoff file.
2. Read [DIGEST](docs/DIGEST.md) completely.
3. Read in full each section it lists for the work at hand.
4. Open further sections when the work reaches them.
5. Build the task's checklist from [CHECKLIST](docs/CHECKLIST.md).
6. Run `tools/check/compliance.py` before saying done.

`python3 -I tools/check/digest_check.py .` checks that every pointer in the
digest names an existing section and that every section is listed.

One copy of the skill serves the four agent tools through symlinks:

```text
python3 -I tools/skill/install.py           # ~/.claude, ~/.agents, ~/.cursor, ~/.config/opencode
python3 -I tools/skill/install.py --check   # report only
```

It also writes a pointer block into `~/.claude/CLAUDE.md`,
`~/.codex/AGENTS.md`, `~/.config/opencode/AGENTS.md` and a Cursor rule, so
the read is required and not left to skill discovery. Run it on every
machine that runs an agent, after cloning this repo to `~/ssbu-mod-playbook`
(`/home/intpa/ssbu-mod-playbook` on the Ubuntu machines,
`%USERPROFILE%\ssbu-mod-playbook` on Windows, where it makes junctions when
symlinks aren't allowed).

## Delegated workers read it too

The read is per agent, not per project: a primary that has read this
playbook does not cover the workers it spawns. Every subagent, teammate or
worker that creates, changes, tests, validates, releases or installs a
plugin, or drives Eden to test one, follows the read order above first: it
reads [DIGEST](docs/DIGEST.md) completely, then in full each section the
digest lists for its work, and opens further sections when the work reaches
them. It builds its own checklist from [CHECKLIST](docs/CHECKLIST.md) and
runs `tools/check/compliance.py` before it reports READY. The brief that
spawns it gives that read order explicitly, names the clone path and records
the commit the worker followed. A worker that cannot read the playbook stops and says so instead of
working from the brief alone.

## The short version

1. Copy a small plugin's layout: pure logic in `model.rs`, tested on the
   host, and hooks in `runtime.rs`. Build it as a cdylib only, so LTO applies.
2. Before you hook anything, guard the game version and the bytes at the site,
   and check whether another plugin on the card already hooks it.
3. Log one install line to `sd:/ultimate/<plugin>/events.log`. Lines per
   event belong in the `diag` build, which Eden tests read. The shipped NRO
   writes only its install line.
4. Run the gates: `cargo test`, then clippy with zero warnings, then the
   no-default-features build, then `cargo skyline build --release`.
5. Boot each Eden profile copy with the full card lineup and all card mods
   ([full-stamp rule and first-mount exception](docs/EDEN.md#full-card-lineup-on-every-eden-run)).
   Script the route to the screen, gate each wait on a log line or a
   screenshot check rather than a fixed sleep, and check the log. Abort a
   run whose precondition line never comes and retry it under the next
   label ([EDEN](docs/EDEN.md), "Queue runs"). If the plugin runs during
   online play, also run two consoles with the desync detector on both
   ([WORKFLOW](docs/WORKFLOW.md) §5).
6. Write a short README with a captioned full-screen MP4. Use a smooth
   GIF only where the preview requires an image. Keep the 1080p evidence
   clip and a 2–3× zoom crop. Write a dated evidence doc whose numbers a
   host-tested script regenerates from the logs ([GIFS](docs/GIFS.md)).
7. Tag, release and install on the Switch only when the operator orders it.
   Installs go over DBI MTP, with readbacks and a rollback copy kept on the
   card (`replace-exefs.py` does the same for Skyline's `exefs/subsdk9`).

## Rules that bite

- **Eden:**
  - Claim and release in `/tmp/deluxe-surface-1007/OWNER-COORDINATION.md`;
    `solo.ps1` does both.
  - Wait while anyone else holds a manual claim. Run at most two Eden instances
    per host on the Yoga, Ally, XPS and Surface, eight in all (operator, 2026-12-01).
    Start only with at least 10 GiB of MemAvailable (9 GiB for a second
    instance). Queue the run so it starts
    itself when the host is free ([EDEN](docs/EDEN.md), "Queue runs").
  - Never use profile `a`, display `:61`, or another agent's runs.
  - Profiles are hard-linked copies (`gv.py prep`); a full copy fills the
    filesystem.
  - Matches use a short ruleset (1 stock, 1:00, items and hazards off)
    unless the test needs a long one ([EDEN](docs/EDEN.md), "Keep matches
    short").
  - A test run plays a runner of recorded segments that had a dry run before
    `Up`. Single presses with a screenshot after each are only for building a
    missing segment ([MACROS](docs/MACROS.md), "Test runs: the runner is
    ready before Up").
  - Group rows: one boot runs every open row that host and build can reach.
    A failed row is fixed or deferred, and the same boot carries on. Each
    run writes a `RESULTS.md` of 20 lines at most; the full compliance report
    is once per phase (MACROS "Test runs", rules 8–9).
  - Use `tools/eden-test/eden_test.py new|up|run|down|all`. Add
    `--backend switch` before the subcommand for a prepared physical rig.
    Eden is the default. Both backends use shared row manifests and verdict files.
    [Eden setup and commands](tools/eden-test/README.md) · [Console setup and commands](docs/CONSOLE-TESTING.md)
    Rows read the game's state instead of assuming fixture indexes, and
    evidence is shot after the HUD settles (MACROS "Test runs", rules 10–12).
  - For a game-side fact, trace the run that's already going instead of
    rebuilding a diag NRO and booting again: persistent `trace.*` points
    (from boot, by symbol from the plugin's ELF, streamed to JSONL) on the
    tracing builds, or a one-shot `edenctl tracepoint arm` ([EDEN](docs/EDEN.md),
    "Instrument the running game without rebuilding").
- **Fixes:** fix the root cause. A workaround (guard, skip, restriction,
  tolerance, lint `allow`, feature gate) ships only after the operator
  approves it ([WORKFLOW](docs/WORKFLOW.md), "Root cause, or the operator's
  approval").
- **Build:** `crate-type = ["cdylib"]` only. An `rlib` alongside turns LTO
  off and leaves code in the resident image the game pays for.
- **Disk:**
  - Give each source copy its own cargo target dir and never share one
    between copies of the same workspace (cargo would link one copy's crate
    into another's build). Share the cargo home per host and toolchain,
    delete targets when the work is done, and check `df -h /` before builds
    and Eden runs (stop below 40 GB; the lifecycle refuses an Eden `Up`
    below 60 GB).
  - In copies, link what is byte-identical and copy what differs or what
    the run writes in place ([WORKFLOW](docs/WORKFLOW.md), "Build caches and
    disk").
- **Git:** publish on Forgejo (`git.syntaxbyexample.com/intpa`), not GitHub.
  Never push, tag a release or write to the Switch without the operator's
  order.
- **Commands:** wrap every local command in a memory and time limit
  (`systemd-run --user --scope -p MemoryMax=… /usr/bin/timeout …`).
  `systemd-run` expands `${var}` on its command line, so put anything that
  uses it in a script file.
- **Docs:** short, dated and evidence only. Don't quote the operator.
