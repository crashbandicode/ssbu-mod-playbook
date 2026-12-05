# Tool provenance

2026-12-05, shared physical sessions. The console runner uses the December 4–5 Switch session’s verified DBI journals, boot and admission receipts, controller mapping observations, OBS split counters and per-row verdicts. The source records are in the TrainingRooms campaign under `artifacts/phase23/hw-console/`. The measured session and planning windows are in [Console testing](../docs/CONSOLE-TESTING.md). The automated physical executor awaits its own authorized handover.

2026-11-30, runner-xplat: room runs select the bridge's file transport, guard against switching off a socket
bridge in a room, and resume capture after the stream reopens. Eden's `bsd.cpp` creates a `ProxySocket` while
the room member is connected (11-13 fork tree); bridge `6a172c0` `src/runtime.rs` `bind`/`park` and
`src/model.rs` `FILE_TRANSPORT` define the listener and marker behavior. Host tests only; no runtime acceptance.

2026-11-29: `library/routes/tables.json` `ui_kind` values come from ssbu-tile-cursor
`src/layouts/sss.bin` at `c60d158`, SHA-256
`9892b3a32e5c0164f051d3a11e06a317561d4edd9dad7b0f28255fc08fb7897e`.
The first five equal the plugin's named constants. Boot `sssk-3e0ce384-surface-2` (Surface, 2026-11-29,
tile cursor `40b3f6a9…`) published exactly these kinds on the 21 tiles its hand rested on: 0 to 8, 11, 19,
22 to 30 and 41. No boot has checked the other 95, and no stage pick has flown through the kind gate yet.

Copied 2026-10-31 from the paths below, unchanged unless the doc that uses
them says otherwise. Paths, hosts, displays and labels inside are this
workspace's. None of these files was in a git repository before.

| Copy | Source | SHA-256 (first 16) |
| --- | --- | --- |
| `eden-solo/gv.py` | `/home/intpa/gsp-visualizer/eden/gv.py` | `f3ca9c324fe2423b` |
| `eden-solo/solo.ps1` | `/home/intpa/gsp-visualizer/eden/solo.ps1` | `8b365ac7fd44984f` |
| `eden-solo/pair.ps1` | `/home/intpa/gsp-visualizer/eden/pair.ps1` | `d033b2ecd0ef1bc0` |
| `eden-solo/to-css.ps1` | `/home/intpa/gsp-visualizer/eden/to-css.ps1` | `5e82b2786bc21401` |
| `eden-solo/record.ps1` | `/home/intpa/gsp-visualizer/eden/record.ps1` | `aabff8a090f0731b` |
| `eden-solo/match.ps1` | `/home/intpa/gsp-visualizer/eden/match.ps1` | `72d685ba4c2b1685` |
| `eden-solo/encode.py` | `/home/intpa/gsp-visualizer/eden/encode.py` | `bd905898b89a7b05` |
| `eden-pair/launch.py` | `/home/intpa/elite-rematch/eden/launch.py` | `95f162242a18d533` |
| `eden-pair/prep.py` | `/home/intpa/elite-rematch/eden/prep.py` | `4e801a4afd4deede` |
| `eden-pair/stop.py` | `/home/intpa/elite-rematch/eden/stop.py` | `81d0da398a526613` |
| `eden-pair/drive.py` | `/home/intpa/elite-rematch/eden/drive.py` | `463dab468b4ad11e` |
| `eden-pair/local_pair.ps1` | `/home/intpa/elite-rematch/eden/local_pair.ps1` | `e8a0f8c9283efc14` |
| `eden-pair/pair.ps1` | `/home/intpa/elite-rematch/eden/pair.ps1` | `c1a281cb3794e267` |
| `eden-pair/solo_surface.ps1` | `/home/intpa/elite-rematch/eden/solo_surface.ps1` | `220e929ad98ed084` |
| `eden-pair/nav.ps1` | `/home/intpa/elite-rematch/eden/nav.ps1` | `e26ecc7bea6cb1cb` |
| `eden-pair/match.ps1` | `/home/intpa/elite-rematch/eden/match.ps1` | `3f6ee6d97253231f` |
| `eden-pair/chain.ps1` | `/home/intpa/elite-rematch/eden/chain.ps1` | `ddddab8032dcf741` |
| `eden-pair/rematch.ps1` | `/home/intpa/elite-rematch/eden/rematch.ps1` | `347c75817d083b1b` |
| `eden-pair/ratings.py` | `/home/intpa/elite-rematch/eden/ratings.py` | `375f3c38880d5285` |
| `eden-pair/grid.py` | `/home/intpa/elite-rematch/eden/grid.py` | `4add710d0325e905` |
| `eden-pair/thumb.py` | `/home/intpa/elite-rematch/eden/thumb.py` | `ca893182c72d494d` |
| `eden-pair/trim_gif.py` | `/home/intpa/elite-rematch/eden/trim_gif.py` | `0e13705c4251cbc3` |
| `switch/deploy-mtp.py` | `/home/intpa/gsp-visualizer/eden/deploy-mtp.py` | `08e1119abd593b80` |
| `switch/upgrade2-mtp.py` | `/home/intpa/gsp-visualizer/eden/upgrade2-mtp.py` | `7d6c49570eefa73a` |
| `switch/remove-mtp.py` | `/home/intpa/gsp-visualizer/eden/remove-mtp.py` | `227616979ccf2604` |
| `switch/upgrade2-ums.py` | written here 2026-11-01 (upgrade2-mtp.py's phases over a mounted card: hekate Nyx UMS or a card reader; adds a remount readback phase) | `0ac7a2ce3a044cf7` |
| `switch/replace-exefs.py` | written here 2026-11-01 (upgrade2-mtp.py's and upgrade2-ums.py's phases for Skyline's `exefs/subsdk9` / `exefs/main.npdm`, one shared transaction over an MTP or mounted-card transport; adds `verify`, `extra_protected` and a readback of the whole `exefs/` folder). Tested against a fake card; one read-only `preflight` ran on the real card 2026-11-01 16:02 ET (`preflight_verified`: `subsdk9` 9959ecb13eab6db8, `main.npdm` 0953885117632821), then an MTP `install` at 22:42Z (the card's `exefs/subsdk9` is ca627e6a91e4a6df, its rollback copy `ultimate/skyline_exefs/backups/pre-ca627e6a91e4a6df.subsdk9`). Added DBI FTP 2026-11-19 using the session and listing patterns from `ssbu-switch-remote/tools/card/own_install.py` at `70e7aa33450de124aea2a580f922da09f3963525` (MIT). The same transaction uses anonymous sessions, double readbacks and its verified archive and a fresh destination listing before any FTP delete fallback. The FTP change was exercised against a loopback fake card. The DBI 912 follow-up accepts 553 from the CWD file probe and verifies the file through SIZE or binary readback. | `d7c166dc8e676809` |
| `switch/tests/fake_gio.py` | written here 2026-11-01: runs the real `gio` and injects faults from a JSON plan (test double for `replace-exefs.py`) | `eae91c5ce8f06d86` |
| `switch/tests/test_replace_exefs.py` | written here 2026-11-01: 38 tests of `replace-exefs.py` on a fake card (success, readback mismatch → rollback, failed rollback, re-run refusal, refusals before card access, both transports); 10 mutations of the script's safety steps each make it fail. On 2026-11-19 added 18 FTP cases, including read-only phases, generic rename refusals, a fresh destination listing before deletion, and verified restoration. The full suite covers 57 cases. The DBI 912 preflight regression verifies CWD followed by SIZE and makes no writes. | `d4495551adaea540` |
| `switch/tests/fake_ftp.py` | adapted 2026-11-19 from `ssbu-switch-remote/tools/card/tests/fake_ftp.py` at `70e7aa33450de124aea2a580f922da09f3963525` (MIT) for serial anonymous loopback sessions, command capture and fault injection Models DBI 912's distinct CWD replies for files and missing directories and its missing-file SIZE reply. | `20e7714fb1accb09` |
| `switch/swap-ums.py` | written here 2026-11-02 (upgrade2-ums.py's and replace-exefs.py's transaction for swapping one installed plugin NRO for another on a mounted card, as one transaction: archive the old NRO on the card, stage the new one, remove, rename in, add data-folder files, read everything back, undo in reverse on a mismatch or interrupt; `watch` trees and free space; refuses the import marker `migration.json`). Tested only against a fake card tree and a read-only copy of the real card (never run on the real card) | `8f505c73dbc670a6` |
| `switch/tests/test_swap_ums.py` | written here 2026-11-02: 76 tests of `swap-ums.py` on a fake card tree (success, reverse swap, readback mismatch → rollback, interrupt before and after the rename, rollback that fails, foreign files left alone, re-run refusal, every refusal before card access); the O_DIRECT path runs with `TMPDIR` on a disk and `SWAP_UMS_EXPECT_DIRECT=1` | `24a82f28145bfb1c` |
| `switch/tests/mutate_swap_ums.py` | written here 2026-11-02: 32 mutations of the script's safety steps; each makes the suite fail (2026-11-02: 32 killed, 0 survived) | `1c9f5cd4c12e5041` |
| `switch/examples/prep-install.ps1` | `<session scratchpad>/prep-install.ps1` | `9f95ef3a514e5061` |
| `switch/examples/mtp-run.ps1` | `<session scratchpad>/mtp-run.ps1` | `3dbbfd6933fbaddd` |
| `switch/examples/prep-remove.ps1` | `<session scratchpad>/prep-remove.ps1` | `82b4a9475663ed55` |
| `switch/examples/mtp-remove-run.ps1` | `<session scratchpad>/mtp-remove-run.ps1` | `7781a8aa785ad526` |
| `build/nro_size.py` | `<session scratchpad>/nro_size.py` | `91f40ad3459e01ca` |
| `build/scan-offsets.py` | `<session scratchpad>/scan-offsets.py` | `2b3281b3de9d2e1a` |
| `release/examples/make_assets.py` | `<session scratchpad>/make_assets.py` | `b91a03bf80cf85e7` |
| `release/examples/publish-releases.ps1` | `<session scratchpad>/publish-releases.ps1` | `bcbb511788bcaaa4` |

`eden-solo/step.ps1` is new: `<session scratchpad>/e18-step.ps1` with the run label as a parameter and `+` for button combinations.

Changed later on 2026-10-31:

| Copy | Change | SHA-256 (first 16) |
| --- | --- | --- |
| `eden-solo/encode.py` | fps `0` keeps the source GIF's frame times | `4fdfec3d1e60f546` |
| `eden-pair/chain.ps1` | copied again: `-GifWidth`, `-GifFps`, `-GifLead` | `fb12cddc7379d9bf` |
| `eden-pair/examples/queued-run.ps1` | new: `<session scratchpad>/online-release.ps1` (elite-rematch e26), plus a header comment and the MemAvailable check | `f1fa430873fb7d97` |
| `eden-solo/examples/retry-batch.ps1` | new: `/home/intpa/ssbu-gnw-judge-log/eden/run_free_batch.ps1` (runs g39–g49), plus a header comment | `0289c04e1564ec0b` |
| `eden-solo/examples/css_check.py` | new: `/home/intpa/ssbu-gnw-judge-log/eden/css_check.py`, plus a paragraph in the docstring | `35a5938b7f5051cc` |

Changed on 2026-11-01:

| Copy | Change | SHA-256 (first 16) |
| --- | --- | --- |
| `switch/upgrade2-ums.py` | verify remounts through the user's systemd manager when polkit refuses `udisksctl mount` over ssh, and checks with `pkcheck` that a way is authorized before it unmounts (the first version left the card unmounted over ssh). Tested on the Surface over ssh with a vfat loop image: the first version failed `NotAuthorizedCanObtain`, this one reached `verified_after_remount` | `0fc2930e1fd9849a` |
| `switch/upgrade2-ums.py` | the card is never unmounted (operator rule): every card read is O_DIRECT (page-cache drop where refused), and verify re-reads in place, checking the mount id is unchanged. Tested on the Surface over ssh with a vfat loop image: every read `o_direct`, `verified_in_place` with the same mount id; after three bytes of the installed NRO were changed in the image behind the page cache, a normal read still showed the old bytes and a second verify failed on that file | `8fba8d5e74772bb6` |
| `switch/upgrade2-ums.py` | after a successful install or verify, prints that the card is still mounted and that the user unmounts or ejects it (the user connects and disconnects the Switch) | `9c4b67412863c078` |
| `switch/upgrade2-mtp.py` | after a successful install, prints that the Switch is still connected and that the user closes DBI | `041b9fa731a9784e` |
| `switch/deploy-mtp.py` | the same closing line after a successful install | `ff82b5ac2b123df1` |
| `switch/remove-mtp.py` | the same closing line after a successful remove | `560194b44417cdde` |
| `switch/upgrade2-mtp.py` | the approval's `data` folder may hold upper-case letters (`ultimate/[A-Za-z0-9_-]+`, as `upgrade2-ums.py` already allowed): the Training Modpack's folder is `ultimate/TrainingModpack`, which the lower-case check refused before any device access | `909b531078fa11cd` |
| `switch/remove-mtp.py` | the same `data` check | `f9b175ac8a7232bf` |

`check/compliance.py` gained a machine row on 2026-11-01: it fails when a
tracked script in the plugin repo, or a script under the playbook's
`tools/switch`, mounts, unmounts, ejects or powers off a disk (`udisksctl
mount|unmount|power-off`, `gio mount`, `umount`, `eject`, `mount`), as a
shell line or an argv list. It flagged the `48b1471` `upgrade2-ums.py`, which
unmounted the card; the current tools and the 24 local plugin repos pass.

On 2026-11-02 `check/compliance.py` reads `src/` recursively for the version, guard, allocator and test rows, and finds the
version in `src/model.rs` or any file under `src/model/`: plugins that split model and runtime into folders
(TrainingRoomsForUltimate: `src/model/`, `src/runtime/`) were reported as failing rows they meet.

On 2026-11-11 (the commit asked for the operator's approval; merged into main as 913fa6e, 2026-11-13) `check/compliance.py`'s release-profile row accepts `opt-level = "z"`
as well as `"s"`; CHECKLIST says when `"z"` may be used (measured). TrainingRooms rc.8 R6: −741,376 B resident, the
timed Eden rows held, and its stack analysis had to read prologues the machine outliner split. Test:
`test_compliance.py` `ReleaseProfile`.

On 2026-11-11 `check/compliance.py`'s refusal row compares refusal text, not touched lines. The lines the branch
removes that the row would count (not comments, assertions, test files or `#[cfg(test)]` items, read in the merge
base's files) give each refusal literal a budget, and an added line whose literals all have budget adds no refusal. A
touched call (`f(b, "…")` to `f(&b, "…")`) or a move between files adds none. A further copy of an existing message
still counts, and so does a refusal offset only by a removed comment or assertion. A base file git can't show gives
no budget. TrainingRooms rc.8's by-reference change was reported as two new refusals. Tests: `test_compliance.py`
`Refusals` (four new cases).

On 2026-11-25 `check/compliance.py` accepts an HTTPS forge media blob URL for a
committed regular MP4 under `docs/media/` and keeps relative sources valid. It
now requires a resolving committed source, checks blob URLs against the
repository's own origin and reports missing attributes and encoding as
advisory notes.
Tests: `test_compliance.py` `PublicationMedia`.

Written for this repo on 2026-10-31, not copies: `check/compliance.py` (fills
the machine rows of `docs/CHECKLIST.md`), `skill/install.py` (links the skill
into the four agent tools and writes the pointer blocks) and
`../skills/ssbu-mod-playbook/SKILL.md`.

Written here 2026-11-04 (TrainingRooms primary), not copies: `assets/bntx_view.py` (decodes the first texture of a BNTX:
Tegra block-linear deswizzle + Pillow's BCn decoder; BC1–BC5, BC7 and RGBA8) `53bdd2c078f1da4e`; `assets/arc_get.py`
(extracts named files from the local stock 13.0.5 `data.arc` with `/home/intpa/ssbu-recomp/tools/nro/arc_extract.py`)
`6d2a2e46f0c3b37f`; `assets/zshim/zstandard.py` (the two calls `arc_extract.py` needs, over Python 3.14's stdlib
`compression.zstd`) `1fb083fa75a184aa`. Checked by decoding stock and Cosmic Destination `stage_1_end` / `stage_2_end`
(BC7, 108x90 and 512x256) and matching them to Eden frames; no host tests yet.

Written here 2026-11-16 (harness-lib), not copies:
- den-runner/routes.py, 
outes_online.py and 	est_routes.py: the shared setup blocks ([ROUTES](../docs/ROUTES.md)).
- den-runner/library/routes/:
  - index.json and macros/: the tile, tap and coin macros were authored there. 
eset-lra, 	r-save and
    	r-load are byte copies of remaining-2's 
eset-center, chord-save and chord-load.
  - 	ables.json: generated by uild_tables.py from TrainingRooms' 
oster_grid.rs and lobby_stages.rs.
- **Proof:** the blocks were booted on the XPS as harness-lib-xps-1, with 11/11 rows passing (ROUTES  Proof).
- **Not booted:** the online blocks restate checks from runtime-calibration-4 and eden-ldn-coexistence, and were not
  booted again.

den-runner/library/routes/refs/main-recorder.png (2026-11-16): the sidebar icons, ROI [1150,160,1230,640], cut from a main-menu recorder frame of harness-lib-ally-1 (reviewed); 1f11f1a2355a14dc.

den-runner/cut_session.py and 	est_cut_session.py (2026-11-16): copied from ssbu-switch-remote ebde113 	ools/host/cut_session.py and 	ools/host/tests/test_cut_session.py; the test's import path now points beside the module. They cut the gif-start/gif-end clips, per-row clips and shot stills out of the one session recording (GStreamer imported lazily). Live proof: live-rec-1 (client 91512f5, playbook 16cc318; artifacts/harness-lib/live-rec-1). 31/31 tests.

2026-11-16 (harness-lib-sol): per-row OBS files imported from switch-remote-2 patch `ebf4d8e2b6d7e25dcad837422b78482763569997`
(base `d77d0b2`): `eden-runner/{runner.py,switch_hw.py,cut_session.py,test_routes.py,test_cut_session.py}` and ROUTES.
The row-start split waits for `RecordFileChanged`; the next split/stop links the closed file into its row and receipt.
Source packet: `smash-training-lobby/artifacts/switch-hw-session-1/playbook-patch/`; live proof supplied by that lane:
`artifacts/switch-hw-clip-proof-1` (three rows, three files). This review made no live OBS or console calls.
Review correction: the still cutter closes the prior decoder before opening the next, reusing one within each file.
`StillResources.test_per_row_stills_keep_only_one_decoder_open` failed with three open decoders on the imported patch
and passes with a peak of one. Validation: test_routes 44/44, test_runner 44/44, test_cut_session 34/34 (with GStreamer).

2026-11-16 (harness-lib-sol), tile-cursor accepted frame-repeat fix: `ssbu-tile-cursor` source `8f830a2`, branch
`frame-repeat` from `15d3f3153278e62510252ed7ce35581af6a5c73d`; compiled on XPS, never Surface. Host Rust 1.98.1
(`48a229cea`), Skyline Rust 1.95.0-nightly (`a423f68a0`, 2026-02-13), Skyline 0.6.0. NRO SHA256
`66f00442eb7a93de3196714aebba85807e106663e4e9d5dbb3894d7c5e071ecd`; new pin
`/home/intpa/trainingrooms-eden-pkg6/nro/aid/frame-repeat-8f830a2/libssbu_tile_cursor.nro` (Surface/XPS/Yoga).
13 host tests, zero-warning clippy, no-default build and release pass. Surface proof `tile-frame-surface-2`: 5/5 PASS;
SSS and CSS held repeats exactly 0->1->2->3 plus shared 2-frame walks to Battlefield 1/Mario 0, Ready to Fight.
Sole approved Surface-calibrated CSS transition deadline 180 s; same image/log discrimination. Earlier run 1 retained
its native-loading timeout at 60 s. Source branch head 84211bc adds only evidence-checker tests after build 8f830a2.
Full provenance and source patch: `smash-training-lobby/artifacts/harness-lib/{tile-frame-PROVENANCE.json,tile-frame-source.patch}`.

2026-11-22 (fusion-g4), setup-call CPU coin runner: `tools/eden-runner/test_setup_calls.py` appends modelled
`tile.cursor/1` CPU fields to the recorded l8w fixtures. `library/routes/topologies/sss-settled-topology.json` is a
byte copy of bridge load 9's settled SSS topology, SHA-256
`b2823df6e24a55f0fe8dc13c54a26299ba50b475b74ea57038de9cbd59c9e3a2`. The four existing tile macros hold their
direction for six frames as approved by the operator; no runtime acceptance is claimed here.

2026-11-22 (fusion-g4), Training setup calls: `test_setup_calls.py` uses modelled `tr.menu/1` input/ACK
transitions; `library/routes/build_tables.py --catalog-only` derives `roster_catalog` from TrainingRooms'
`src/model/swap/choices.rs`, with source checkout, commit and SHA-256 recorded in `tables.json`. The authored
`tap-l1` and `tap-r1` macros use the existing `tap-a1` frame shape and plain L/R masks. No runtime acceptance is claimed.
`test_setup_calls_rework.py` adds modelled race, timeout, settings and compatibility probes following lead review.

2026-11-22: `eden-runner/test_harvest.py` tests no-op, new-segment, new-gate and dry-run harvests against a
temporary library (5 host tests); `2eb13ee5204f28cc`.

2026-11-22: `eden-runner/trace_text.py` and `test_trace_text.py` port the read side of compact-strip's
`strip_trace.py` and notice-ui's `notice_steps.py`; `cb1781bf25583f07` and `2c7547a9f442f262`.
The 15-line real trace fixture is `eden-runner/fixtures/trace-text/set-text-excerpt.jsonl` (`418ecc8cb4c813ce`);
its source and sequences are in `eden-runner/fixtures/trace-text/PROVENANCE.md`. Twenty-six reader host tests; no live boot
proof yet.

2026-11-22: `eden-runner/trace_attempts.py` ports marker decoding from edge-juggle
`evidence/tools/attempt_boundaries.py` and plan registers from `compare_attempts.py`. The Pyra and Hero excerpts
in `eden-runner/test-data/` are identified with their full source paths and SHA-256 in `test_trace_attempts.py`.
The marker's form field is the stage form, not the CPU form. No live acceptance is claimed.

2026-11-22: `eden-runner/trace_attempts.py` also reads the separately armed `planner_chose` point in trace
order. `test-data/cp1b-hero-level9-none.jsonl` is an exact release/terminal excerpt from the Hero trace named
in `test_trace_attempts.py`; its source interval 312411–312685 contains no planner entry. These are host
decoder and control-flow probes, not runtime acceptance.

2026-11-22: the 12 `library/routes/macros/wizard-{direction}-{coarse,medium,fine}` analog pulses
are authored from Eden's `macro_file.h` full-state JSON schema: full tilt for 10 or 2 frames and 0.35 tilt
for 1 frame. Actual TrainingRooms controller-poll counts and wizard behavior need runtime proof.

2026-11-22: `library/routes/tr-menu-kinds.json` records supported direct row control kinds from
TrainingRooms `aad616bc` `src/model/menu/table.rs` (full source SHA-256 in the file), excluding
recording-owned `playback_loop`; the `tap-x1` macro is `tap-a1`'s full-state shape with X's mask.
Retired practice-mode and hitbox slots are handled from `practice_games.rs` and `legend.rs`.

2026-11-22: `library/routes/tr-setting-widths.json` records the product row widths from TrainingRooms
`7d962416` `src/model/factory.rs` DEFS, cross-checked against its product-written settings fixture.

2026-11-24: `routes.LogCursor` returns each line once. The held cursor compared the paths size, taken before its
read, with its position after it, so an append during the read looked like a truncation and the log came back from
its first line (A1 trace boot `rc15-a1-trace-2ddba1f-xps-2`: eleven times in one receipt, the file itself only
appended to). The cursor now checks the open file after the read, knows a file by device and inode, and finds the
text it read last in a replaced file. A replaced file it cannot place is left out and counted (`unqualified`); only
lines appended to it afterwards are returned, and what the old handle still had is dropped with it. `rotates=True`
keeps the read from the first byte for a plugins own rotating logs; `routes._log_cursor` chooses it by the file, never
for the bridge captures log (a Switch instance names that one file `diag_log` and `bridge_log`). `test_routes.py` `LogCursorTests` are host tests on temporary files, one with a writer thread and one
with `ui` lines in the shape of that boots; no runtime acceptance is claimed.

2026-11-24: `tools/eden-runner/packet_gate.py` and its tests use throw-away Git repositories shaped like
TrainingRooms `71158421` `src/model/bridge_state.rs` and `src/model/practice_state.rs`. The button table maps the
plugin's logical order in `src/model/chords.rs` at `71158421` to `recipe_macro.BITS`. The optional witness test
compares the extractor with a recorded `tr.menu` snapshot when supplied. Host tests only; no runtime acceptance.

2026-11-24: `eden-runner/fixtures.py` ports the Recording page role switch from
`dispatch-pack-v2/xps/waiting_room_docs.py` and `rm_lobby_retake_steps.py`, the popup role from `repro_hw.py`, and
the first-use Guard sequence from `f15_room_steps.py` and `edge_steps.py` onto the canonical state readers.
The waiting-room mark and readback, including the waiting-battle predicate, and the offline seed settings follow
`install2/flight-prep/xps_fd_room.py` and `xps-stop-71158421/xps_fd_room.py`; the latter seeds Behavior Stop rather
than Attack. Panel readback follows `dispatch-pack-v2/xps/docs_lobby_tail.py`.
`take-p1-ground-jump` and `take-p1-jump-only` are compiled from `f10/fixtures/take-T.json`; X as Jump has not been
checked against a run profile. `tap-zr1` and `recording-popup-chord` reproduce the flown `rm-tap-zr` and
`rm-popup-chord` frame shapes. Host tests only; no runtime acceptance.

2026-11-24: `eden-runner/test-data/i2-play-p1-chord.edenmacro.json` is copied from
`install2/flight-prep/dispatch-pack-v2/yoga/segments/i2-play-p1-chord.edenmacro.json`, SHA-256
`437b038c2da32690c3ee43c923ca3c9d9e0fe97a70eb69bfdb75eeb523e66cb3`. The event extractor tests model
TrainingRooms `71158421` `src/model/bridge_events.rs` lines 23–26, 45 and 132. Host tests only; no runtime acceptance.

2026-11-24: `eden-runner/fixtures.py` ports finite watch qualification from
`dispatch-pack-v2/xps/bridge_watch_steps.py`, field parsing from `f16_judge.py` and effective partner readback
from `f15_room_steps.py`, using canonical native state, log cursor and bridge request helpers. The fighter
lines in `test_fixtures.py` are modelled, not recorded. Host tests only; no runtime acceptance.

2026-11-24: `eden-runner/runner.py` separates visual and deterministic blockers, binds visual reads to
runner captures, and ties producer receipts to packet and canonical runner inputs. Offline fake-client
regressions model the reviewer and F10 missing-delivery controls; host tests only, no runtime acceptance.
Named GIF outputs are excluded from the input identity, including nested and recovery steps; collisions
with packet inputs are refused and do not gain that exclusion.

2026-11-24: `eden-runner/runner.py` binds visual reads to the still's own capture, an explicit source,
or a unique matching capture; duplicate hashes no longer select an arbitrary receipt. Judge verdicts
clear visual blockers only, leaving deterministic blockers unresolved. Host tests only.

2026-11-24: `eden-runner/fixtures/bridge-on/stub-on-yoga-71158421/bridge.log` copies lines 1–40 from
`rc15-i2-71158421-yoga-1/out/bridge-run/bridge.log`; SHA-256
`0f47489cad7530d5e5f6e1aefb95399f6cc13ee0265dfd72b84bbabb0f6ca076`.
`events.log` copies lines 1–4 from that run's `out/post-run-offline/user/sdmc/ultimate/ssbu-hw-bridge/events.log`;
SHA-256 `c80f086732a0ef13253a2edccb7d66ce1b07d525768278a5e0ae73a90992804d`.
These are host test inputs, not runtime acceptance of this change.

2026-11-24: `eden-runner/packet_gate.py` bridge provider tests model `src/native_ui/mod.rs`,
`src/proto2.rs`, `src/hooks.rs`, `src/model.rs` and `src/runtime.rs` in bridge commits
`ed2655d4` and `1a9b28ad`.
Host tests only; no runtime acceptance.

2026-11-24: The `eden-runner/library/cases/expect_fighters` and `reach_training` cases cut whole recorded
bridge-log lines without editing them. Source `152629cd` is
`rc15-fix-152629cd-yoga-training-1/out/bridge-run/bridge.log`; source `71158421` is
`rc15-i2-71158421-yoga-1/out/bridge-run/bridge.log`; source `ib-practice` is
`ib-practice-publisher/combined-yoga-main-1/out/bridge-run/bridge.log` in the phase23 artifacts.
The cut files and SHA-256 values are:

| Case JSON | Source and one-based lines | Cut file SHA-256 |
| --- | --- | --- |
| `expect_fighters/accept-tk06.json` | 152629cd: 2, 18830–18838 | `1be82a1217bced288c50072970da7d6720ee24f31da829d4bbcead5c2c65834c` |
| `expect_fighters/reject-other-fighter.json` | 152629cd: 2, 18830–18838 | `1be82a1217bced288c50072970da7d6720ee24f31da829d4bbcead5c2c65834c` |
| `expect_fighters/reject-other-boot.json` | 152629cd: 2, 18830–18838 | `1be82a1217bced288c50072970da7d6720ee24f31da829d4bbcead5c2c65834c` |
| `expect_fighters/reject-missing-roster.json` | 71158421: 2, 9396–9399 | `98d570fb690c9388628952090dab970aa3ff5e3430ae8a7424066c60051c541b` |
| `expect_fighters/reject-missing-body.json` | 71158421: 2, 9390–9394, 9396 | `c5ea4a2694c904bc1cd28c868876e556a4431cec16874c07352e26fb9b93a73a` |
| `expect_fighters/reject-other-run.json` | 71158421: 2, 9397–9398, 9401, 9405–9408 | `6568bb08c9a3bd32c1c5e1613166c38f957e8c682d110e9f0fb9ff9f0e3637ad` |
| `reach_training/accept-docs-enter-training.json` | 71158421: 2, 8184, 9409–9413 | `167ed58f9724cea66239470038ed28981706f46731cc5693ca0f036422a90842` |
| `reach_training/reject-other-fighter.json` | 71158421: 2, 8184, 9409–9413 | `167ed58f9724cea66239470038ed28981706f46731cc5693ca0f036422a90842` |
| `reach_training/reject-other-stage.json` | 71158421: 2, 8184, 9409–9413 | `167ed58f9724cea66239470038ed28981706f46731cc5693ca0f036422a90842` |
| `reach_training/reject-other-boot.json` | 71158421: 2, 8184, 9409–9413 | `167ed58f9724cea66239470038ed28981706f46731cc5693ca0f036422a90842` |
| `reach_training/reject-missing-roster.json` | 71158421: 2, 8184, 9396–9399 | `1d3fb68bf365d14baead5f2b4f984556902457ed426feee8f512b250248c41f7` |
| `reach_training/reject-other-run.json` | 152629cd: 2, 18786, 18830–18834 | `d9be3ddeb732a2a8cb1f8e09604f3fc4ef8cffd5e5023691314754c27e0c56e9` |
| `reach_training/reject-no-stage.json` | 71158421: 2, 9409–9413 | `ef32d8a3da408ec5497fd9ae297fd55062e6c199da00740be0330f5e0c5a6cb4` |
| `reach_training/reject-superseded-stage.json` | ib-practice: 49661, 55199, 82764, 82851–82855 | `4b2da8a5ca838e189718efc9507dcff4c4249893bfbb0f6f20108021a83524bb` |

The missing-roster cases end after the old CPU goes and before the new CPU appears. The missing-body case has no
fresh fighters reply in that interval. Reach stage lines come from the current connection. In the superseded-stage
case, the recorded Training stage 308 is superseded by Battlefield 0 before the recorded roster reply. The
wrong-stage case requests Battlefield against the recorded Final Destination stage. These are host test inputs,
not runtime acceptance of this change.

2026-11-24: `eden-runner/test-data/bridge-ui/c5efb86/src/native_ui/mod.rs` excerpts
`/home/intpa/ssbu-hw-bridge` commit `c5efb86`, `src/native_ui/mod.rs` lines 13, 513–530,
763–780, 885–970, 973–979 and 1040–1045; full blob SHA-256
`4903f85b558dc78da4d02436b25f3b190c206604a3d43a714c39d5ac39b42b85`.
`eden-runner/test-data/bridge-ui/c5efb86/src/native_ui/pause_focus.rs` excerpts the same repository
and commit, `src/native_ui/pause_focus.rs` lines 26–63 and 65–71; full blob SHA-256
`a90f1485e42aa34408cdee15a0f0cb45f4350ce74d2dba86b21eb946ee0ee843`.
`eden-runner/test-data/bridge-ui/ed2655d4/src/native_ui/mod.rs` excerpts the same repository,
commit `ed2655d4`, `src/native_ui/mod.rs` lines 507–524, 634–711 and 714–720; full blob SHA-256
`265aa2441a219d917066d3ed60a090836dce15cacb90fe7f51ed7f7133d9df4e`.
Host tests only; no runtime acceptance.

2026-11-24: `eden-runner/test-data/bridge-ui/95abb28/src/native_ui/mod.rs` excerpts
`/home/intpa/ssbu-hw-bridge` commit `95abb2829574c49f28789cd2a9c3df63a1181d0b`,
`src/native_ui/mod.rs` lines 15, 982–1117 and 1388–1391, joined in that order and unchanged; full blob
SHA-256 `8033bb93846cb19243e8dcc86f178b5ecda23fa375eb584f1e5bdf23cdcf05ce`. It holds the test-only
`fn encode` inside `impl Sample` (line 994), the real state-block writer after it, and the two test
module declarations the file ends with.
Host tests only; no runtime acceptance.

2026-11-24: `eden-runner/packet_gate.py` G9 supports shared-hook
`EFFECT_JUDGES` and library cases. Host tests only; no runtime acceptance.

2026-11-24: `eden-runner/packet_gate.py` G9 checks fixture effect hooks in
test rows under the shared-hook case rules. Host tests only; no runtime acceptance.

2026-11-24: `eden-runner/slow_clock.py` finds host tests that depend on real time: it runs one test module
plainly and again with every `time.monotonic`, `time.time` and `time.perf_counter` read a fixed delay later
than the one before, clocks bound as default arguments included, and lists the tests that pass only plainly.
A test counts when its method, one of its subtests or a fixture of its class or module fails slowed.
`eden-runner/fake_clock.py` is the clock those tests use instead: it moves only when the code under test
sleeps or a fixture spends time. `test_native_picker.py` and `test_trace_attempts.py` use it; at 0.3 s per
read 73 and 63 of their tests failed before and none after (the first version of the harness missed
failures inside subtests and printed 55 and 60). Caps and expected outcomes are unchanged. Not
covered by the harness: real sleeps, and a clock stored before the slow run starts. Host tests only; no
runtime acceptance.

2026-11-24: `eden-runner/fixtures/bridge-on/stub-on-yoga-e-run1/bridge.log` preserves whole
lines 1–3, 12–60, 1092–1140, 51271–51319 and 51325–51373, in order, from the
`rh-e-yoga-01` run's `out/bridge-run/bridge.log`. Fixture SHA-256:
`f534b27244793f852ef5e665da9d11d6e83f15e5def9a0d73e667b6f4c7b4880`.
The first cut left out the providers replies; this cut retains each selected block's reply.
The intervening repeated Title-family and unrelated capture lines were cut. The post-press prompt
ordering in the host test is modelled, not a recorded skip. Host tests only; no runtime acceptance.

2026-11-24: `eden-runner/runner.py` and `judge_queue.py` consume captured still
freshness for visual reads and async verdicts. Host tests only; no runtime acceptance.

2026-11-25: `eden-test/eden_test.py` `down` removes the run's stage copy and the raw recordings its own row
receipts bind to a verified clip, after checking, before the lifecycle's prune, that no other run's config or journal,
the shared base, `.keep`, an open ledger claim or a process needs them; what it keeps is listed in
`out/down-cleanup.json`. `eden-runner/runner.py` names the raw recording in the gif receipt (`capture`). The
process rule follows `remote-gate.ps1 -Action Done` (smash-training-lobby `primary-tools`, 2026-11-25). Host tests
only; no runtime acceptance.

2026-11-27, runner-xplat: `eden-runner/portable_lock.py` and `test_windows_startup.py` were cherry-picked
from `a5e106d` (ally-slot-sol, 2026-11-20, "ALLY SLOT READY"), which had never landed.
`eden-runner/host_os.py`, `test_host_os.py` and `test_xplat.py` were written here.
`eden-runner/film.py` and `test_film.py` were written here; the take contract, file names and receipt keys
follow `smash-training-lobby/artifacts/phase23/refilm/film-1/packet/rows/docs_take.py` and `cap-video.sh`.
The probe replaces `dark_replay.py:_film_probe` (ffprobe) and `refilm/film-2/host/fps-buckets.sh`.
The Windows-host relay and controller commands in `eden-test/eden_test.py` follow
`phase23/ledge-trap/eden/out/{launch_owned,run_owned,prepare_remote}.py`.
Proof so far: host tests on Linux and the Ally's Python, the Ally `film.py smoke`, and the Ally
`go --prepare` (`xplat-ally-2`): tar+scp and target staging, `go_new` from the shared base, packet gate OK,
runner READY and lifecycle preflight ok through the relay. Boots `xplat-ally-3` through `-9`
claimed, ran the boot row and released through the relay. `-3` through `-7` failed the bridge row.
`-3` selected no host interface; `-4` selected Wi-Fi while the Ally source profile had airplane
mode enabled; both reported guest socket errno 107. `-5` and `-6` reached the stub-on Title
window without an active UI observation; the two `-6` same-boot retries were refused by the
input-since-load guard on base `236a5bb`. `-7` failed under a superseded interpretation of the
bridge's publication frame. The Title read had asked every 100 ms without waiting for a reply;
on the Ally a reply took about 200 ms, at 3.1–3.5 ms a line against about 0.25 ms on Linux.
Why the per-line timing differs is not established. The route now keeps one Title read in flight and retries an
unanswered read after 2 s; this Title fix passed in four boots. In `-8`, the boot,
bridge and training-route rows passed; toggle failed before input with
`ssbu.ui: incomplete, inactive or wrong-schema observation` and film did not run.
In `-9`, boot, bridge and training-route passed; toggle failed before input with
`ssbu.ui: incomplete, inactive or wrong-schema observation`, and film did not run.

2026-11-28, bridge upkeep: `ssbu-hw-bridge` commit `b5f9d9f` refreshes the native-UI
mapping and polls its publisher between reply lines and during settle, with a separate
clock deadline for between-line publication. Its gates and unit tests passed, but no boot
shows it was necessary and it is not deployed to any shared input. Its release NRO SHA-256 is
`cd16ac8d08292c7d1802bda06755e2596b8e5aaa66510ca35fe2eb24e6c43b90`.
With that NRO, `xplat-ally-10` passed boot, bridge, training-route, toggle and film.
The Crouch toggle stored `[1, 0]` from `[0, 1]`, then `[0, 1]` from `[1, 0]`.
Its 10 s take had 568 frames, captured 56.8 fps and distinct-frame rates of 25 minimum
and 36 median per second, below the film lanes' 55-per-second publication bar.
`xplat-yoga-2` passed boot, bridge and training-route; its first Crouch change
stored `[1, 0]` from `[0, 1]`, but the second failed with
`ssbu.ui: incomplete, inactive or wrong-schema observation` 0.09 s before a fighter-loading
notice. Film was omitted there: Yoga had no ffmpeg on PATH or in its staged location.

In Training, inactive `ssbu.ui` blocks occurred with both bridge builds on both hosts:
1 of 11 in Ally-8, 2 of 11 in Ally-9, 2 of 17 in Ally-10, and 2 of 17 in Yoga-2.
The inactive reads that failed `tr_set` preceded a TrainingRooms `Fighters: Loading 8/10 ·
Ready Fighters …` notice by 0.49 s, 0.67 s and 0.09 s in Ally-8, Ally-9 and Yoga-2
respectively, while TrainingRooms was loading fighters in the background. Other inactive
blocks occurred 0.6–1.7 s after `CPU Character: CPU fighter applied` or in the first seconds
of Training (`Loading 4/9`). The Training observer ran at 19.1/s, 19.4/s and 21.1/s on
Ally-8, -9 and -10 respectively, and 28.8/s on Yoga-2 (32 ms sampling allows 31.2/s).
Ally-8 and -9 used bridge `5917e54f…`; Ally-10 and Yoga-2 used `cd16ac8d…`.
The previous settings-file and `tr.menu` attributions are withdrawn; why a read is inactive
is not established. In those boots, `tr_set` treated one inactive read as final. The file-transfer re-read was reverted;
it never acted in a boot because each route step creates a fresh `BridgePickerIO`.

2026-11-28, Training read: the menu owner wait retries validated inactive `ssbu.ui` reads
within its existing cap and fails closed without an active observation. The host tests passed.
With the deployed bridge `5917e54f…`, `xplat-yoga-3` passed boot, bridge and the diagnostic
watch row, but the scene watch overran the bridge's event ring: `since 1290` returned
`gap` with oldest 1633 and latest 1888. Training-route correctly refused at
`enter_training`; it was not a Training read-fix regression. Toggle did not run and there
was no film row. With the same deployed bridge and no watch row, `xplat-yoga-4` passed
boot, bridge, training-route and toggle. Crouch read and stored `[0, 1]` → `[1, 0]`, then
`[1, 0]` → `[0, 1]`; neither `tr_set` received an inactive `ssbu.ui` reply, so neither
waited through one. There was no film row. Why earlier reads became inactive remains
unestablished; the raw observations are in the lane's files.

2026-11-28, Ally second Eden slot (proposal): after the GPU's memory went from 5 GB to 2 GB, one pinned Eden (`fps-ally-mem-3`) used 7.67 GiB working set and 5.24 GiB private, leaving 9.4 GiB available and 18.0 GiB committed of 24.95 GiB; `WindowsHost.max_eden` is 2 under the unchanged 9 GiB second-instance floor. Host tests only; no two-Eden run yet.

2026-11-28, film: on the Ally's 120 Hz panel a 60 frames/s test pattern stored 54.9 frames/s with 43–57 distinct frames/s at 60 Hz, versus 60.0 stored and 58–60 distinct frames/s in three 120 Hz new-frame/CFR-60 runs; Windows capture now uses the panel rate and CFR. Host tests only; the fix has no runtime acceptance.

2026-11-28, film foreground: Ally `fps-ally-gate-smoke2` passed a 10 s take showing another program throughout (600 frames, one distinct); the take now brings Eden forward and records window coverage. Host tests only.

2026-11-28, film coverage: Ally `fps-ally-film-1` reported Eden foreground while always-on-top Armoury Crate SE covered the film for all 10 s; the take now refuses overlapping windows above Eden. Host tests only.

2026-11-28, film monitor coverage: Ally `fps-ally-win-3` measured Eden's full-screen window as the work area ([0, 0, 1920, 1044] of 1920x1080, maximised frameless); the take now refuses a window that does not cover its monitor. Host tests only.

2026-11-28, film end check: Ally `fps-ally-gate-b1` passed the opening window checks and filmed the taskbar strip for 10 s; in `fps-ally-gate-b3` a repeated front step brought the taskbar back over Eden. The front step now leaves a front, uncovered window alone and the take checks the window again when the recording ends. Host tests only.

2026-11-28, film cover exception: with any overlap counting, RustDesk's helper window (class `Tao Thread Event Target`, 22×22, layered and click-through, no layered attributes, screen pixels unchanged) would refuse every Ally take; it was above Eden during the clean `fps-ally-gate-b3` take. It alone is skipped, by class and process name, and listed in the receipt. Host tests only.

2026-11-29, film native backend (gamepad-crisp): `film.py` recorded through Eden's own MP4 recorder (`recording.start` with `format: "mp4"`, Eden release 3 `native-mp4-2026.11.29`) when `recording.status` reported a `format`, and used the ffmpeg desktop capture only for `backend: "desktop"`; an Eden without the native recorder was refused; written here on the take contract above. Host tests on the Surface. Review by rv-hit-streak added three corrections: the recording Eden reports must be 1920x1080 (a 21:9 setting gives 1920x822), a runner STOP releases the recorder, and the retired `film.py smoke` command required `--backend desktop`. Flown once on each of two hosts on the pinned release 3 (boot, bridge, Training, then `film:fullscreen` and `film:record` 10 s twice): Yoga `film-native-yoga-1` (`h264_vaapi`; 595 frames with 56 to 60 distinct per second, then 600 with 60 in every second) and Ally `film-native-ally-1` (Media Foundation AMD encoder; 595 frames with 57 to 60, then 600 with 60 in every second). All four takes are 1920x1080 from a 1920x1080 picture with no dropped frame, and stills show the game alone. Outside that run pair: the enlarged-picture and wrong-size refusals, the release on STOP, the refusal on an older Eden, desktop capture on this version, the 3 s wait after a full-screen switch (added after these takes), the XPS and the Surface.

2026-12-04, native-only Eden takes: `film.py` now permits only the built-in
MP4 recorder. It refuses explicit desktop capture before recorder setup or
take input and refuses an Eden build without the MP4 endpoint capability.
This removes the desktop recorder and its standalone smoke command. ffmpeg
remains available for analysis of existing recordings through `film_probe`.
The [filming rule](../docs/GIFS.md#documentation-and-tutorial-mp4s) gives
the approved workflow and what to do if the host cannot keep pace.

2026-12-04, archived desktop capture results (2026-11-27 to 2026-11-29)

These observations came from the retired desktop recording workflow
documented in `docs/GIFS.md` at `59ed22e`.

On 2026-11-27, the Surface and Yoga had no ffmpeg on `PATH`. The Ally
recorded 179 frames in its 3 s `ddagrab` smoke at 1920x1080, or 59.67
captured frames/s. The Windows recorder took each new desktop frame at
the panel refresh rate and wrote a constant 60 frames/s. On 2026-11-28,
a 60 frames/s test pattern on the Ally's 120 Hz panel yielded 54.9 stored
frames/s and 43–57 distinct frames/s when captured at 60 Hz. Capturing at
120 Hz and writing a constant 60 yielded 60.0 stored frames/s and 58–60
distinct frames/s in each second across three runs. That change improved
recorder cadence. The number of distinct frames remained bounded by the
frames Eden presented.

The Windows recorder filmed the whole desktop. It matched the live Eden
PID and creation time to the run journal before raising the window. It
refused to start if another window stayed in front, a visible window
(including an always-on-top window) covered any part of Eden, or Eden
failed to cover the monitor. On the Ally, Windows maximized windows that
had a maximize button, and Qt sized a maximized frameless window to the
work area. The Eden fork fix `fix/windows-borderless-covers-screen` had
yet to be released on the Ally.
The recorder skipped raising a window that was already in front and
uncovered because repeating that step in `fps-ally-gate-b3` had brought
the taskbar back over Eden. At the end it failed the take if Eden had
lost the foreground, lost full monitor coverage, or become covered. Any
positive overlap from a visible, non-minimized, non-cloaked window above
Eden counted. The sole exception appeared as `ignored_above` in the
receipt, for RustDesk's 22×22 `Tao Thread Event Target` helper. On the Ally
the helper sat above every window and was measured to draw nothing.

Window coverage was checked only at the start and end. In `fps-ally-gate-b1`,
the opening check passed and the recording still showed the taskbar
strip. `gdigrab` measured 47–55 frames/s on the Ally and was excluded as
a recording option. Ally recording required the interactive session,
where a one-shot scheduled task launched the recorder with `pythonw.exe`.

The `xplat-ally-10` film row passed using `ddagrab`. It recorded 568 frames
over 10.0 s at 56.8 captured fps, with a minimum of 25 and median of 36
distinct frames per second and `length_vs_cap=1.0`. Its cadence fell short
of the film lanes' 55-distinct-frames-per-gameplay-second publication
bar, so the take did not establish publication-quality capture on the
Ally. The bridge logged the following near the start of the take, based
on the last request's host/guest clock alignment. It described the
preceding 10 s.

```text
[Bridge] speed fps=57.80 ratio=0.9633 frames=578 ms=10000 frame=6750 wall=1434740831
```

Linux `x11grab` had been tested only on the host. The film lanes had run
their own GStreamer capture. The guide recorded that every host had pinned
a release with the native recorder by 2026-11-29. The Yoga and Ally
release 3 runs that day exercised native recording and left desktop
capture on that release untested.
