# Recording, playback and combo drills

Training admission measures the active tag's gameplay bindings using physical 155 ms button holds and fenced fighter callbacks. The row reuses a measured button only on the same boot. The packet records the observed bindings in `control-mapping.json`.

Configure your controller, capture source and game files using the [console setup and session command](../../../../../docs/CONSOLE-TESTING.md).


Materialize this packet with `tr-smoke/materialize.py --packet <hw-recordings>`, the admitted source tree/commit, the NRO SHA and the full card pins. The same rows and pad segments run on Eden and on the physical controller. `routes:parity_training` enters stock Battlefield Training as Pikachu and Link.

Run the packet through the parity session so its pre-input data snapshot exists before the first button. `parity-session.json.file_inventory` contains original relative paths and hashes. Each newly allocated file is reserved in `recording-footprint.json` before its pad action. A returned file must pass the bridge's length and SHA checks before entering `parity-owned-files.json`. The macro JSON, position track and named start save belong together. After normal or interrupted Close, checkout compares the stopped tree with the pre-title baseline and the paths reserved before input. It copies and verifies new in-scope files before removing them, restores existing files byte-for-byte, and stops before writing if anything outside the footprint changed. Checkout also covers files created before the bridge could return a hash. Keep the original session directory for `restore-from-baseline`.

On an empty profile, TrainingRooms can create `recording-index.json` before the first recording. Start the title through the same managed checkout that took the pre-title snapshot. The first bridge admission reads the index on that boot and checks the exact factory bytes, including the empty migration lists. Later reservations compare the live file with that startup receipt or the last confirmed recording action. An unexplained index or a change of boot stops the reservation. Keep the session directory and the preserved file if checkout reports a collision.

The native page places recent IDs first, suppresses repeats, then orders the remaining files by case-sensitive display name. Identical names retain catalog order, with an ordinary macro before a chain. The recording picker uses its own ordinary-macro catalog order. When naming a chain or combo, the runner skips occupied filenames, backup filenames and existing display names.

The original recording sequence creates two role takes, one chain and one live combo. Including the first-use recording adds one macro, one position track and one linked start save. Together those rows create five logical recording assets across eight recording-content paths. Three linked start saves bring the count to eleven new paths, or twelve if the game first creates its recording index. The missing-start row retains and verifies a copy of its own start save before native Delete. On its five-row file menu, the row binds the open save and reads its exact ID back from the game. It confirms Bind is On, moves to Delete and records the cursor, ID and archived digest in `delete-target.json` before pressing A. A different bound ID stops the row and the previous binding is restored. A bound donor or a backup beside it requires a fresh disposable fixture. The existing settings/index can also change and are included in the terminal comparison. `recording-counts.json` reports the actual logical count, created paths, recording bytes and total bytes after each creation. The session limit is eight paths containing recording data and 2 MiB of recordings; each file is checked against 256 KiB.

### Saved combo and placement checks

These four checks use a fresh private Battlefield Training session on Pikachu/Link. Keep Mario’s `combo-1` inactive before selecting the foreign drill. Placement can reuse a qualified, stationary run-owned recording. If it needs a new take, it reserves its macro, position track and linked save before recording. The session’s eight-path recording limit still applies. The packet ships the two native combo files the game will browse. [Mario jab link](fixtures/combo-1.md) · [Kirby angled side tilt](fixtures/kirby-tilt-up-2.md)

On the Eden host, materialize the packet with the same admitted release and card pins as the other recording checks. Use a fresh run label with `go --prepare` or `new --from` and take `RUN` from its output. The following commands run from the playbook root. The first one verifies each file and declares its exact per-instance destination in the prepared config. Use the same instance in the materializer and the command below. When using a managed remote host, dispatch the lifecycle commands through its normal controller relay. [Eden runner setup](../../../../eden-test/README.md)

```text
python3 -I -B RUN/rows/recording_fixtures.py RUN --instance offline
python3 -I -B tools/eden-test/eden_test.py check RUN
python3 -I -B tools/eden-test/eden_test.py up RUN
python3 -I -B tools/eden-runner/eden_checkout.py baseline RUN --instances RUN/state/instances.json --instance offline
python3 -I -B RUN/rows/recording_fixtures.py RUN --baseline
python3 -I -B tools/eden-test/eden_test.py run RUN --fixture-session RUN --rows recordings-training,recording-edit-placement,recording-other-fighter,recording-combo-connections,recording-drill-footer
python3 -I -B tools/eden-test/eden_test.py down RUN
```

Before confirming placement, the runner reads the linked Save's unique title and the single-macro overwrite choice on the native prompt. It checks both fighters' positions, the active P1 recording, the macro and position-track bytes, and the linked Save again in the same picker visit. An ambiguous name or changed file stops the row before writing.

Before selecting Drill, the runner checks the focused Mario label and the open file breadcrumb against the included v0.5.3 crops. The current drill must be empty or restorable through a qualified native label. When the drill starts empty, terminal checkout restores the recording index after the title closes. A different render that cannot reproduce the label leaves the activation ungraded.

On the physical backend, the starting fixture must already contain the two matching files under `ultimate/TrainingRooms/combos/`. Use the console session checkout and the same row selection. A missing or different original leaves the dependent row pending setup. The live row rechecks the bytes by bridge transfer. Terminal checkout restores the original index and settings, archives newly allocated recording data and compares the entire starting inventory. On Eden the config pins apply only to the private profile. Keep the terminal restoration receipt with the row films.

| Ledger | Row | What establishes the result |
| --- | --- | --- |
| 70 | `recording-edit-placement` | The pad records a stationary take, edits its own linked start and replays it. Compare the actual P1 start to the edited save and the unchanged CPU position. Native undo must recover the original save bytes and replay position. |
| 46 | `recording-other-fighter` | At `keep-current-luigi`, read the Fighter Mismatch prompt. At `foreign-drill-ready` and `foreign-drill-grade`, read the named Mario link and its actual grade with Luigi; a positive damage delta alone cannot establish the displayed grade. |
| 44 | `recording-combo-connections` | At `save-last-action`, read the action help. At `focused-combo`, inspect the focused Kirby link, its complete `release · ↑→ A · release` events and its separate `drift ↑→`. |
| 49 | `recording-drill-footer` | At `save-last-action`, `comparison-footer` and `focused-combo`, follow the change from action help to Mario to Kirby. The Kirby footer must show `Recorded on Kirby`, the complete link title, three events and drift. |

For rows 46, 44 and 49, use the native movie and the times from the corresponding take in `record-read --film … --at …`. Record what the picture shows at those times. The fighter, file hashes and cursor checks establish which file supplied the expected text.

### Recording library checks

For the four checks below, start Battlefield Training with Pikachu and Link on a disposable session whose recording index has never shown the shortcut reminder. The game accepts an absent index or an existing index with the marker unset. Preserve the original index and save library through the normal checkout. Select the rows in the order shown. Their shared fixture is one stationary Player 1 recording made on the pad. The seen marker, active donor and its files carry across these four rows. Row-local options and roles are restored on exit. Terminal checkout restores the pre-session index, including selection history, and the original files. The regular recording procedures can still be selected on a used index.

| Ledger | Row | Action and verdict |
| --- | --- | --- |
| 36 | `recording-first-reminder` | Record, wait for the shortcut reminder to clear, then stop. Play the new take. The runner checks its persisted marker, first notice, active playback and absence of a second reminder. |
| 28 | `recording-file-active` | Reopen the inactive macro, press Right for 88 ms to assign it to Player 1, then Left for 88 ms to clear it. The runner identifies the open file before changing the role. An active file must agree with the native role ID. For an inactive file, the displayed macro name must be unique across ordinary macros and chains. Its enabled linked start must also distinguish that file from others of its kind. If either check fails, the runner stops before changing the role. The runner checks both role IDs after each change and restores the initial assignment. |
| 27 | `recording-file-indicators` | In the recording, compare the Save states and Macros counts with `file-indicators.json`, read the list footer, then read the macro breadcrumb, orange floppy before its linked start name, and file controls. Use `record-read --film` with the three times from `saves-count`, `macros-count-footer` and `file-start-footer` in this take. |
| 35 | `recording-missing-start` | Delete the run-owned linked start save through its file menu. Play the stationary take from a different position. The runner checks the game notice, active playback, both fighter positions and the remaining save hashes. |

| Runner row | Input and evidence |
| --- | --- |
| `recording-popup-roles` | ZR+Right 100 ms, ZR 100 ms, B 88 ms. Read both roles and restore the initial role. |
| `recording-player-take` | Reset L+R+A 300 ms, native 610/240 ms approach, mapped Jump 155 ms. Record 100 ms, walk 0.60 for 135 ms, four mapped Attack taps held 50 ms at 200 ms intervals, Record 100 ms. Read four distinct jab spans, walk, damage, role, start and track. |
| `recording-player-replay` | X 88 ms on the pop-up macro list chooses Loop 1 or 2. ZR+Left 100 ms plays the selected take. Read the first warp, movement-gated stop and retained damage across two passes. |
| `recording-cpu-take` | Trim Off and CPU role. Record for three Link Up taunts held 100 ms at 1.8-second intervals, using 133 ms Record chords. Check three mapped taunt edges and P1’s unchanged selection. |
| `recording-mash-interrupt` | Set only Mash Jump with Hitstun and enable interruption. ZR+Up 100 ms, actual taunt, P1 grounded Attack 133 ms. Read CPU damage, airborne Jump, grounded idle and playback ending. |
| `recording-joint` | Assign the same P1 take to both roles. CPU-only Play restores idle P1 and drives the CPU walk/jab. One 150 ms ZR+Left+Up report then produces native “both”, two jabs and positive damage. Restore both roles. |
| `recording-chain` | Rank the two owned IDs in New chain. Name it through the positively identified native keyboard, read ordered members, enable Taunts, replay. Verify the first start, first-pass damage, second-action taunt and retained damage. Check the next picker excludes the chain. |
| `recording-live-combo` | Switch through the native character grid to Mario/Ryu. Two mapped jabs at frames 0/14. Save last combo through its native keyboard. Read the two variants, TRUE link, recorded fighter and selected drill. |
| `recording-combo-grade` | Use the Recording-file Drill action, helper On and After an attempt = Keep playing. Capture the live attempt and the helper On/Off/On with its grade. Return to Pikachu/Link. |
| `recording-mismatch` | Read the stock Fighter Mismatch header for Cancel, Keep and Switch while Player Swapping is Off. Use fenced fighter and playback readbacks to distinguish their effects. Review three captures from the Cancel take. The timing strip is visible in `before-prompt`, hidden in `mismatch-cancel-prompt-strip-hidden` and visible again in `after-cancel`. Submit one `record-read` for each capture. |

The release-relative `coverage.json` preserves the original PASS, PENDING-SETUP and EXCLUDED entries independently for EF-REC-01 through -18. EF-REC-05 did not produce a saved combo in the console run. EF-REC-08 verified the macro mismatch choices, while a second distinct combo drill remained unavailable. The drill, crop and local lobby clauses retain their original limits. The native dual report does not establish mapped-input equality for both seats on every simulation frame.

### Console-only rows on the tested Eden release

| Row | Why it needs the console |
| --- | --- |
| `recording-chain` | Eden closes the native keyboard after submitting the chain name, but the game creates no named macro file. |
| `recording-live-combo` | Eden closes the native keyboard after submitting the combo name, but the game creates no named combo file. |
| `recording-combo-grade` | The drill needs the named combo created by the previous row. It must be the only combo on the native page because the file action shows the same value for every combo. |

Both the current release (`22126d5d`) and the earlier release (`ceea2a54`) showed the expected text before submission. Plus submitted the chain. A on OK submitted the combo. The release log does not expose the keyboard return value. On console, check the game-written files and their hashes before attempting the dependent playback or drill.

## Grading the recordings

Use the materialized plan and output directory from the console setup and session command linked above. Stock Training admission, popup roles, player replay, mash interruption and joint playback have machine verdicts. For the remaining rows, use the named native movie and its cue offsets. On Eden a take named `record-player` produces `record-player-1080p-capture.mp4`. On Switch use the corresponding named cut in the session recording.

| Row | What to look for | Registered still name |
| --- | --- | --- |
| `recording-player-take` | In `record-player`, between `start-position` and `capture-ended`, check that the HUD identifies P1 while Pikachu records. At `reopened` the Player tab must show the new Pikachu macro and linked start save from `record-player-proof.json`. | `record-player-reopened` |
| `recording-live-combo` (Switch) | In `live-jab-link` at `first-link`, the strip must label Mario’s Jab 1 → Jab 2 TRUE. In `save-live-combo` at `drill-ready`, confirm the helper shows the newly named one-link drill ready. | `save-live-combo-drill-ready` |
| `recording-combo-grade` (Switch) | In `combo-grade`, compare `ready`, `clean-grade` (1/1, streak 1, best 1/1) and `late-grade` (0/1, missing follow-up, streak 0, best 1/1). Include the helper-toggle observations below in the same verdict. | `combo-grade-clean-grade` |
| `recording-cpu-take` | In `record-cpu` check the CPU recording tint during Link’s three Up taunts between `start-position` and `capture-ended`. At `reopened` the CPU tab must show the new Link macro with its linked start save from `record-cpu-proof.json`. | `record-cpu-reopened` |
| `recording-combo-grade` (Switch) | In `combo-helper-toggle`, compare `with-grade`, `grade-hidden-strip-remains` and `same-grade-restored`. The helper disappears while the strip stays, then the same grade returns. Include this in the combo-grade verdict. | `combo-grade-clean-grade` |
| `recording-chain` (Switch) | In `chain-picker` at `ordered-two` the jab recording must precede the taunt recording. At `taunt-after-jabs` in `chain-playback`, P1 taunts with the first recording’s damage retained. At `eligible-recordings-only` the new chain must be absent from the next picker. | `chain-picker-ordered-two` |
| `recording-mismatch` | In `mismatch-cancel`, at `strip-before`, `prompt-strip-hidden` and `strip-back`, confirm the timing strip is visible, disappears beneath Fighter Mismatch with Keep current fighter and Switch to recorded fighter, and returns after B. The hook checks both fighters after the choices. | `before-prompt`, `mismatch-cancel-prompt-strip-hidden`, `after-cancel` |

For a row with passing gates and a pending picture verdict, look up the named capture’s PNG filename in the row receipt’s `captures` list. Run this command from the playbook root, replacing the placeholders with this run’s paths and using PASS or FAIL according to what you saw. Describe each required cue in `--text`. For the mismatch row, submit each of its three listed stills separately. A failed machine gate keeps its recorded failure.

```text
python3 tools/eden-runner/runner.py record-read <rows.json> --out <out> --rows <row-id> --reader "<name>" --verdict PASS --text "<what was visible at the named cues>" --still <out>/<row-id>/<capture-file.png>
```

To grade a cue directly from the native movie, use the same `record-read` command with `--film` and `--at`. The shared guide gives the exact arguments and explains how to find the original. [Record a picture verdict](../../../../../docs/CONSOLE-ROWS.md#record-a-picture-verdict)


### Fighter Mismatch and the first Training visit

For ledger #47, run `recordings-training,recording-fighter-choices` with both bundled native combos. Pikachu must differ from both recorded fighters. The row reads Player Swapping Off before activating each distinct drill, checks the recorded fighter and both file hashes, then answers Keep and Switch. Read `drill-fighter-choices` at `keep-answer`, `switch-answer` and `switch-native-pair`. Compare these moments with the fenced native kinds in `drill-fighter-choice-proof.json`. The row restores both fighters and the two options. Run the standard closed-title checkout to restore the original recording index.

For one combined #46/#47 proof, materialize with `--variant recording-luigi-switch` and select `recordings-training,recording-other-fighter,recording-luigi-switch` in that order with both packet combos installed by the standard fixture checkout. Begin as Pikachu/Link. The first row qualifies the Mario file, selects Keep as Luigi, and restores the original pair. The proof row sets Luigi by pad, keeps Luigi on the Kirby drill, and selects Switch on the Mario combo-1 drill with Player Swapping Off. It restores the originally admitted fighter pair. The answer observer has eight seconds to identify both labels and the selected outline before A. On builds publishing `question` and `question.answer`, the row requires `fighter.recording` and the selected `keep` or `switch` before input. Older providers report an empty underlying list while a panel owns the pad. The picture references in `refs/fighter-question.json` identify the selected answer on a 1280×720 native game capture. An unregistered viewport or expired observation stops the input. The actual drill ID and fenced fighter pair establish the outcome after each answer.

Ledger #65 is opt-in. Materialize with `--variant first-training-welcome` on a genuinely fresh profile. Take the standard closed-title baseline before loading the game. A present settings file or its recovery image consumes the fixture. The row loads the admitted title once, records stock Main, and observes the first CSS Start and Training on the same boot. For a combined take select `first-training-welcome,recordings-training,recording-fighter-choices` in that order. The middle row checks the first-visit receipt against the live boot, selects the usual Pikachu/Link fixture and measures the active tag. Ordinary materialization retains the usual Training admission.

In the original `first-training-welcome` film at `notice-1` through `notice-6`, read Welcome, Open Menu, Save State, Load State, Input Record and Input Playback, including the displayed controller chords. Read the full return entry from `return-css-start` through `return-complete` for recurrence. The hook preserves the sampled headers/bodies, bridge frames, timestamps, sample gaps and two authenticated settings reads with `intro_seen=true`. Enter the original film basename, cue time and observation using `record-read --film … --at …`. This procedure measures same-boot CSS re-entry. An independent cold result needs a subsequent separately admitted boot with the first visit’s saved settings, its own native entry film and a fresh marker read. Retain the session settings baseline for terminal checkout on success or failure.
### Six-recording hot list (ledger #30)

Opt in with `--variant recording-hot-five` and select `recordings-training,recording-hot-five` for the flight. Use a dedicated private profile. The original index has seen its recording reminder, so use a separate profile for first-reminder verification. The [fixture provenance](fixtures/hot-five/PROVENANCE.md) and [byte hashes](fixtures/hot-five/originals.json) identify the native index, its six Mario recordings and six linked Saves.

On Eden, run `python3 -I -B RUN/rows/hot_fixture.py RUN --instance offline` after ordinary private preparation and before Up. It checks the source bytes and declares the 13 private files in the prepared instance. Take the standard closed-title baseline after Up and before title load, then run `python3 -I -B RUN/rows/hot_fixture.py SESSION --baseline`. On a physical target, admission requires an independently approved private checkout with those same originals. Pass `--fixture-session SESSION` to the row runner. The row rechecks original hashes, native IDs, frame lengths and native menu count before A. A mismatch stops the row.

In the `recording-hot-five` film, read the highlighted Macro 1 below the hot group at `cold-recording-before-use`. At `new-first-row-before-y`, Macro 1 must be the first visible entry. Compare the other visible names with the native index in `recording-hot-proof.json`. The complete hot list must be 1, 6, 5, 4, 3, with Macro 2 evicted. At `same-first-row-after-y` check that Macro 1 stays first while the Place first footer changes. The row must restore the previous Place first value before leaving the popup. Enter the film basename, cue time and what the picture shows with `record-read`. The provider reports the native list, role, row count and selected ordinal. `recording-hot-proof.json` supplies the saved index order and before/after Y frame and hash. The row restores the active role selections. Close the title and use the session checkout to restore the original index bytes, including use stamps, and verify the full baseline before releasing the profile.

The focused Kirby page title has exact references for two captured viewports. The 1280 x 720 original came from the native drill-footer row. The 1920 x 1080 original came from the native shared-combo row on TrainingRooms v0.5.3; the focused card and footer showed Kirby. Each reference uses the 1280 x 720 BOX-normalized title crop, and the original screenshot dimensions choose the reference before scoring. The [reference manifest](refs/combo-label-references.json) records each source frame, crop hash and coordinates. The regression cards preserve the surrounding native outline from (346, 386) to (1230, 426) in normalized coordinates, cropped at each original resolution.
