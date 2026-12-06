# Hitbox choice on Battlefield

Configure your controller, capture source and game files using the [console setup and session command](../../../../../docs/CONSOLE-TESTING.md).

Training admission measures the active tag's gameplay bindings using physical 155 ms button holds and fenced fighter callbacks. The row reuses a measured button only on the same boot. The packet records the observed bindings in `control-mapping.json`.

Run the family before another game records on this boot. The setup uses native Training with Pikachu and Link. The session admits the complete card, preserves the original settings and layout inventory, and supplies the default eight-poll ZR + D-pad Down Record binding. All scored actions use the pad. Both backends run the same hook.

| Row | Native evidence | Review from the original movie |
| --- | --- | --- |
| choice-cold | Two Down holds of 88 ms traverse Record Trace, Projectiles break targets, Record Trace. | The bridge supplies every focused row. |
| choice-jab | Record a jab, choose body slots 0 and 1, and traverse the six-action group. Hash-read a course at each two → one → zero change. A removes exactly the second key. Y followed by Y clears the remaining key. | List entry #1, first-Y confirmation, and the empty list after confirmation. |
| moving-prepare | Load the preceding trace’s run-owned retained Jab course. Draw T1 right at speed 1×, Back and forth On, then place the static spare. Hash-read both anchors, the path and the full key. Use the Run settings CPU = Show control for paired fighter reads and restore the observed option after the matched trials. | Keep the observed course and grounded origin for subsequent controls. |
| moving-selected | From Ready 0/2, neutral B for 90 ms leaves T1 intact. The boot-measured Attack for 133 ms then scores 1/2. Require a fresh selected moving-break event, Retry Ready 0/2 and Stop idle. | Confirm Wrong 1, then Valid 1 / Wrong 1 / 50% with only the spare remaining. |
| moving-any | Keep the course and Jab. Change Target requirements to Any hit. The same neutral B breaks both targets and emits the ordinary moving-break event. | Read T1 and the spare from the native movie. The original physical row completed in 43 advancing frames. |
| moving-fair-purple | Load the run-owned Jab course. Place a 2× reversing red at the recorded forward-air height and a 1× moving purple at Jolt height. Use one measured Jump and forward Attack, then grounded neutral B. | In the same aerial, Wrong 1 then Wrong 2 on the intact red. At the purple burst, the start-over notice and both returning discs agree with a native running clock returning to Ready/0. Source only. |
| moving-feedback-floor | Keep the course, floor pose and 90 ms neutral B fixed. Run both Off, flash Off with accuracy On, then both On. The +660 ms stills locate the casts. | Use one actual Jolt/T1 overlap frame per arm. Both Off hides both clues. With accuracy On, both casts show the same intact T1 and Valid 0 / Wrong 1 / 0%. Only flash On shows the wrong-hit feedback. The historical Off film lacked visible overlap. |
| moving-restore | Restore the cleared course, original options and grounded Training spawn before Thunder. Recheck all admitted layout hashes. | The fixture checkout owns scratch layout removal. |
| choice-thunder-record | Record down + B from grounded Pikachu, find the first active frame, select #8 and #9, then remove #9. Compare every saved fingerprint field, including the distinct line hashes. | Two selected projectiles, then #8 alone. The editor timeline is picture-only. |
| choice-thunder-top | Author one target 94 world units above P1. #8 only scores 1/1 under Random per target. | High target breaks with HUD 1/1 and Valid 1. |
| choice-thunder-any | Place the red 74 units above the same grounded P1. Any hit scores 1/1 with #8 retained. | Native done at 1/1 with the same floor pose supplies the verdict. |
| choice-thunder-wrong | Keep the identical saved middle geometry and floor position. #8 only keeps score 0/1 through at least 66 advancing attempt frames. | Inspect the native cast, red flash and returning rings with a positive Wrong count. |
| choice-restore | Restore the active draft, options and original pose. The native cursor hovers each known scratch anchor before the physical B 88 ms hold and release; the provider must report the new count. The session checkout identifies scratch files by their recorded path and hash. | Compare the course restore and final native state. |

Find the row’s exact take basename, cue and expected picture in [the catalogue](catalog.json). For movie and still locations, pending reads and the command that records the grade, use [Grading a saved run](../hw-eggs/README.md#grading-a-saved-run). The runner grades choice-cold, choice-thunder-any and choice-restore from their checked effects.

Use at most three time-selected crops per row for claims carried only by the picture. Preserve cue timestamps, original frames, distinct-frame probe, actual game FPS samples and any under-55 cause with its evidence. Use the timestamps from the current movie to locate the contact and recovery.

For a fullscreen Eden run on a dedicated display, set the documented instance option `screenshot_target` to `screen`. On the verified private 1920×1080 XWayland display, a GRenderWindow screenshot still showed an earlier paused trace after the player had returned to Training. The screen target reflected the native recorder. The original Eden MP4 and its actual source resolution are recorded for every row.

To prepare an Eden packet from this checkout, run this from the playbook root.
Use a **new** output directory, the source tree and full commit for your release,
its NRO SHA-256, and the matching 21-plugin card pins. `CARD-PINS.json` is
the packet author's lineup file. Check that its `plugins` object maps each NRO filename
to the SHA-256 in the prepared Eden configuration. Use the instance key from that
configuration in place of `offline` if it differs.

```text
python3 -I -B tools/eden-runner/library/packets/tr-smoke/materialize.py PACKET --packet tools/eden-runner/library/packets/hw-hitbox-choice --instance offline --tree RELEASE-SOURCE --commit FULL-COMMIT --nro-sha256 NRO-SHA256 --pins CARD-PINS.json
```

Pass that output directory as `--rows PACKET` to the [shared family command](../../../../eden-test/README.md#run-a-shared-family-on-eden).
The standalone fixture tests run with `python3 -I -B test_hitbox_choice.py` from this directory.


## File custody

The session snapshots the TrainingRooms directory before the first physical input. All rows declare settings.json and events.log because menu navigation can persist the last page and the game can emit first-seen events. Training also admits recording-index.json at initialisation. The purple/rehit and Restore rows also declare that index because loading a course with a bound named save updates the binding. The packet reads the named save and never authors one.

Each native Save reserves a fresh layouts/*.json filename in parity-course-cleanup.json before input, then replaces its pending entry with the SHA-256 of the verified native bytes. Restore loads the run-owned backup of the original draft. That Load increments the backup's used field. No pre-existing layout is selected for Load. The native checkout checks every admitted layout, including its use counter, against the original inventory, and verifies every run-owned hash. The session restores baseline root bytes after closing the title and removes only recorded run-owned paths. If a pre-existing layout changes during the session, preserve it and its original snapshot for the session coordinator's named restore. The session report records the final hash comparison.

To grade a cue directly from the native movie, use the same `record-read` command with `--film` and `--at`. The shared guide gives the exact arguments and explains how to find the original. [Record a picture verdict](../../../../../docs/CONSOLE-ROWS.md#record-a-picture-verdict)
