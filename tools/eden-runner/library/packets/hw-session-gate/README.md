# Recording discard and the ordinary Smash session gate

This opt-in packet expects **TrainingRooms v0.5.4**. Its setup and four test rows share one boot. Eden and Switch each need their own run and verdict. The ordinary Smash row requires someone to read the stock screens while the row drives the controller. Native validation of this packet is pending.

## Materialize and run

Use the candidate source tree, its full commit, the SHA-256 of the matching TrainingRooms NRO, and the actual staged 21-plugin lineup. Choose a new packet directory and an owned private fixture session. Both backends use the claimed boot for file reservations and checkout. A separate output directory holds the row receipts and films. Before loading the game on Eden, configure an unlimited release trace point for the entry of `training_rooms::runtime::features::recorder::on_load_request` in the ELF paired with the admitted NRO. Use its exact ELF symbol as the target in `libtraining_rooms.nro!SYMBOL`. The counter must increase on the positive manual Load and stay unchanged through both ordinary Smash matches. A driver with a separately verified release placement point can pass its passive `load_counter(ctx)` to both callables. For a correlated native trace, C accepts a passive `before_chord(ctx, boot, before)` immediately before its one manual Load and a `trace_witness(ctx, boot, before, landing)` after the native two-seat landing. Bridge frames and trace sequence numbers have independent clocks. The Switch uses the two native landing witnesses, stock and credited Results, role and file reads, and the original film.

```sh
python3 -B tools/eden-runner/library/packets/tr-smoke/materialize.py PACKET --packet tools/eden-runner/library/packets/hw-session-gate --instance offline --tree CANDIDATE_TREE --commit FULL_COMMIT --nro-sha256 NRO_SHA256 --pins CARD_PINS.json
python3 -I -B tools/eden-test/eden_test.py all --from EDEN_CONFIG.json --label FRESH_LABEL --owner OWNER --rows PACKET --fixture-session SESSION_ROOT
```

For a booked physical session, materialize another copy with `--hardware --instance sw` and point the scoped rig config at that copy. The shared console entrypoint is `python3 -I -B tools/eden-test/eden_test.py --backend switch all --from SWITCH_SESSION.json --label FRESH_LABEL`. The fixture coordinator snapshots the original plugin files before the first controller input. [Shared family invocation and result codes](../../../../../docs/CONSOLE-ROWS.md#run-a-shared-family)

## Attending the Rules screen

The ordinary Smash row checks for an interrupted ruleset edit before asking the game to leave Training. On Eden, the row checks the native window before each recorder request. If the stock naming keyboard is visible, the row withholds that request. Switch uses the physical recording session.

The observer reads the entire ordered list of saved Rules cards before the edit and again during checkout. Enter the focused preset name from each fresh picture. On the first card supply `edge=top` and Down. For each following card supply `edge=card` and Down, or `edge=bottom` and Observe when the picture shows the end of the list. The row checks the native card ID, slot and label after every move, including the return to the original card. A different, missing or extra card leaves the restoration unconfirmed. On recovery the row inventories the live Rules list before opening the owned preset. It requires the original slot, native ID, unique name, Stock 1 and clock. In the editor it reads Stage Hazards On before any setting change. For an inspection A, report the focused Edit or Advanced Rules label from the current picture. A different owned card or value stops recovery. An unrelated changed card is recorded by slot and left untouched while the owned card is restored. The final walk reports any remaining difference from the original inventory. The recovery inventory is saved as `ruleset-full-roster-before-restore.json`. The before and after inventories are saved as `ruleset-full-roster-before.json` and `ruleset-full-roster-after.json`.

## What the four rows check

| Row | Procedure and evidence |
| --- | --- |
| `recording-discard-reset` | Start a CPU take, move it right, then quick-reset. The later same-boot observation must show idle capture and both bodies at the reset destination. Compare the recording selections, Save binding, native list counts and file hashes before and after. |
| `recording-discard-quit` | Repeat the live CPU capture, quit to Training CSS, re-enter Battlefield with Pikachu and Link, verify both fighters and check idle capture and the unchanged library. |
| `recording-discard-load` | Prepare a new grounded two-role Save in Training. While recording the displaced CPU, issue Load. Prove the accepted placement of both actors against that Save, the idle recorder and the unchanged library. Keep the Save bound with automatic KO loading enabled for the next row. |
| `ordinary-smash-session-gate` | Enter ordinary local Smash from stock Main. Use normal Smashville, Stage Hazards On and one stock, with the same two fighters and CPU level in both matches. Exercise the recording popup, Record and Load. P1 loses the first match and wins the second. Each stock loss, credited KO, and subsequent position fence belongs to that match and boot. Keep both post-KO fences and compare them independently with the positive Training landing. The practice fields must stay idle and all bindings and tracked file hashes must hold. |

The first three rows write `ROW-ID/ROW-ID.json`. Their recorded cues include `take-active`, `capture-ended` and `library-unchanged`. The Quit take adds `left-training`. In the last row, use `ordinary-smash-session-gate.json`, `local-smash-result-1.json`, `local-smash-result-2.json` and `local-smash-navigation.json`. On Eden a release trace counter covers both bouts, starting from the same point that fired during the accepted Training Load. The physical session has no plugin diagnostic log. Each fighter sample uses the native scene and the complete reply to the current fighters request. Each bout also records successive practice-menu observations from the shield, combat and stock transition. The physical evidence uses the accepted Training landing, two fresh post-KO position fences, stock transitions, independently read Results panels and the native recording.

Attend the current still for the rules, stage, fighters, CPU level and Results. At each Results screen confirm the winner portrait, placement cards, winner's one KO and loser's one fall. The protocol binds each answer to the observed boot and still digest. [Stock navigation and response format](../../../../../docs/ROUTES.md#attending-one-observation)

The ordinary Smash row requires two separate HUD reads. On Eden, read `p1-lost-stock` in the original `ordinary-smash-bout-1-1080p-capture.mp4` or in `ordinary-smash-guard-2-and-ko-1080p-capture.mp4` if the guard was extended. Read `cpu-lost-stock` in `ordinary-smash-bout-2-1080p-capture.mp4`. Use the exact time in each movie's matching `-take.json`. Retain both named originals with their receipts until the batch is merged.

On Switch, use the finalized and registered OBS original listed as `clip` in the row receipt. Each bout has its own non-overlapping interval with a `take-start`, `take-end` and stock loss mark. Use the `seconds` for the loss mark in that bout's `-take.json`. Keep the single continuous original and both take receipts. Each still comes straight from the original.

At each cue, verify the unobstructed normal HUD and check for any practice strip or notice. Run the command once per cue. Each read registers its own still and clears only that cue's review. Leave a missing or obscured view pending. A visible practice strip or notice is a FAIL. [Record a picture verdict](../../../../../docs/CONSOLE-ROWS.md#record-a-picture-verdict)

```sh
python3 -I -B tools/eden-runner/runner.py record-read PACKET/rows.json --out OUT --rows ordinary-smash-session-gate --reader READER --verdict PASS --text "OBSERVATION AT CUE" --film OUT/ordinary-smash-session-gate/MOVIE.mp4 --at CUE_SECONDS
```

## Stock ruleset recovery

The ordinary Smash row **needs a person present on Switch** until the recovery path has passed on Eden with a seeded mid-row refusal. The native ruleset is stored outside the TrainingRooms folder. Before editing it, the row writes the original preset, stocks, clock, Stage Hazards, stage cursor and form alongside the intended changes in `local-smash-ruleset-recovery.json`. The claimed boot retains this receipt if the runner is interrupted.

A refusal triggers a bounded same-boot attempt from qualified local Smash menus, with readback of the saved preset and stage cursor. If the screen or readback cannot be confirmed, the row verdict and session summary report **ruleset NOT restored** with the original values and controller steps. Use those values when completing the ruleset checkout by hand. A recovery that succeeds after an interruption leaves the original row failed.

## First use of Recording

On a fresh profile the first Recording shortcut displays a reminder and writes the recording index. The discard rows show the reminder before measuring the take. They use Play on an unbound seat. If both seats have a selection, or Parry is running with only the CPU seat free, the current grounded fighters must match a completed native Reset landing from this boot, including both kinds, positions, facing and damage. Without that witness the row stops before Record. It discards the neutral take with Quick Reset and checks both fighters again. The setup film and `discard-first-use.json` retain the notice, its expiry, both inventories and both index digests. The measured trial requires the complete index SHA to stay unchanged. The standalone accepted Load does this setup before the native Save captures either fighter. With the reminder already acknowledged, the row proceeds directly to the trial.

Row A keeps its existing preparatory Quick Reset. It captures the original and landed fighters on the same boot and pins the producing row's `native-reset-landing.json` under the run output. On an occupied unseen profile the entry pair must still match the native Training setup or a previously witnessed Reset landing before that input. Rows B and C can use the same original receipt. They do not reset to obtain eligibility.

## Save ownership and checkout

A previously bound Save must be the only original Save. Otherwise the native Bind Off display cannot identify it during checkout, and setup stops before changing settings. An unbound catalog can contain multiple Saves.

The fixture captures the original Save binding, option values and settings SHA before enabling Save States and Auto-load on death and choosing Mirroring None. It hashes existing Saves, reserves an absent numbered file, unbinds the old Save with the pad, and checks that the index is unbound before sending the single Save chord. `ko-native-save.json` contains the boot, ID, relative file, SHA-256 and both grounded actors. `prepared-save.json` preserves the checkout details. No imported or prewritten Save is required.

After the second match the stock route restores the same preset's Stock 3, clock, original hazards and stage cursor/form, reads the persisted preset again, and returns to stock Main. The standalone checkout re-enters the original Training pair, restores the old Save binding and option values, and returns to stock Main on the same boot. `session-checkout.json` identifies the owned Save and final stock screen. After title close, the fixture coordinator restores existing baseline files byte-for-byte and removes the run-owned Save only at its claimed SHA. Retain the terminal inventory and any failed comparison. The return through the stock rules and Training checkout still needs its first native proof.


For the shared release shield check, pass the passive `guard_evidence(ctx, bout, state)` to the ordinary Smash row. It returns the bridge boot, the two native actor IDs in seat order, and the current interval's `cpu_hit`, `shield_damage` and `native_break` booleans with the underlying evidence. The first guard lasts eight seconds. If it falls short, the row retains that receipt and film, starts a separate native film, and checks fresh local VS frames, the same stage, both actors and one stock each. One further eight-second guard is available. Each passing interval needs the CPU hit, shield damage and native break with its film. The second guard and KO use `ordinary-smash-guard-2-and-ko`; its receipt is `ordinary-smash-guard-2.json`.
