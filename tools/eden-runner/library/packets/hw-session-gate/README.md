# Recording discard and the ordinary Smash session gate

This opt-in packet expects **TrainingRooms v0.5.4**. Its setup and four test rows share one boot. Eden and Switch each need their own run and verdict. The ordinary Smash row requires someone to read the stock screens while the row drives the controller. Native validation of this packet is pending.

## Materialize and run

Use the candidate source tree, its full commit, the SHA-256 of the matching TrainingRooms NRO, and the actual staged 21-plugin lineup. Choose a new packet directory and an owned private fixture session. Both backends use the claimed boot for file reservations and checkout. A separate output directory holds the row receipts and films. Before loading the game on Eden, configure an unlimited release trace point for the entry of `training_rooms::runtime::features::recorder::on_load_request` in the ELF paired with the admitted NRO. Use its exact ELF symbol as the target in `libtraining_rooms.nro!SYMBOL`. The counter must increase on the positive manual Load and stay unchanged through both ordinary Smash matches. A driver with a separately verified release placement point can pass its passive `load_counter(ctx)` to both callables. For a correlated native trace, C accepts a passive `before_chord(ctx, boot, before)` immediately before its one manual Load and a `trace_witness(ctx, boot, before, landing)` after the native two-seat landing. Bridge frames and trace sequence numbers have independent clocks. The Switch uses the two native landing witnesses, stock and credited Results, role and file reads, and the original film.

```sh
python3 -B tools/eden-runner/library/packets/tr-smoke/materialize.py PACKET --packet tools/eden-runner/library/packets/hw-session-gate --instance offline --tree CANDIDATE_TREE --commit FULL_COMMIT --nro-sha256 NRO_SHA256 --pins CARD_PINS.json
python3 -I -B tools/eden-test/eden_test.py all --from EDEN_CONFIG.json --label FRESH_LABEL --owner OWNER --rows PACKET --fixture-session SESSION_ROOT
```

For a booked physical session, materialize another copy with `--hardware --instance sw` and point the scoped rig config at that copy. The shared console entrypoint is `python3 -I -B tools/eden-test/eden_test.py --backend switch all --from SWITCH_SESSION.json --label FRESH_LABEL`. The fixture coordinator snapshots the original plugin files before the first controller input. [Shared family invocation and result codes](../../../../../docs/CONSOLE-ROWS.md#run-a-shared-family)

## What the four rows check

| Row | Procedure and evidence |
| --- | --- |
| `recording-discard-reset` | Start a CPU take, move it right, then quick-reset. The later same-boot observation must show idle capture and both bodies at the reset destination. Compare the recording selections, Save binding, native list counts and file hashes before and after. |
| `recording-discard-quit` | Repeat the live CPU capture, quit to Training CSS, re-enter Battlefield with Pikachu and Link, verify both fighters and check idle capture and the unchanged library. |
| `recording-discard-load` | Prepare a new grounded two-role Save in Training. While recording the displaced CPU, issue Load. Prove the accepted placement of both actors against that Save, the idle recorder and the unchanged library. Keep the Save bound with automatic KO loading enabled for the next row. |
| `ordinary-smash-session-gate` | Enter ordinary local Smash from stock Main. Use normal Smashville, Stage Hazards On and one stock, with the same two fighters and CPU level in both matches. Exercise the recording popup, Record and Load. P1 loses the first match and wins the second. Each stock loss, credited KO, and subsequent position fence belongs to that match and boot. Keep both post-KO fences and compare them independently with the positive Training landing. The practice fields must stay idle and all bindings and tracked file hashes must hold. |

The first three rows write `ROW-ID/ROW-ID.json`. Their recorded cues include `take-active`, `capture-ended` and `library-unchanged`. The Quit take adds `left-training`. In the last row, use `ordinary-smash-session-gate.json`, `local-smash-result-1.json`, `local-smash-result-2.json` and `local-smash-navigation.json`. On Eden a release trace counter covers both bouts, starting from the same point that fired during the accepted Training Load. The physical session has no plugin diagnostic log. Each fighter sample uses the native scene and the complete reply to the current fighters request. Each bout also records successive practice-menu observations from the shield, combat and stock transition. The physical evidence uses the accepted Training landing, two fresh post-KO position fences, stock transitions, independently read Results panels and the native recording.

Attend the current still for the rules, stage, fighters, CPU level and Results. At each Results screen confirm the winner portrait, placement cards, winner's one KO and loser's one fall. The protocol binds each answer to the observed boot and still digest. [Stock navigation and response format](../../../../../docs/ROUTES.md#attending-one-observation)

To grade the final visual claim, open the original registered movie in `ordinary-smash-session-gate/`. Locate `p1-lost-stock` and `cpu-lost-stock` in its take JSON, and record the actual times. The normal HUD must be unobstructed at each stock loss with no practice strip or notice. Use the two original times with `record-read --film … --at … --at …`. A missing or obscured view remains unverified. [Record a picture verdict](../../../../../docs/CONSOLE-ROWS.md#record-a-picture-verdict)

## Save ownership and checkout

The fixture captures the original Save binding, option values and settings SHA before enabling Save States and Auto-load on death and choosing Mirroring None. It hashes existing Saves, reserves an absent numbered file, unbinds the old Save with the pad, and checks that the index is unbound before sending the single Save chord. `ko-native-save.json` contains the boot, ID, relative file, SHA-256 and both grounded actors. `prepared-save.json` preserves the checkout details. No imported or prewritten Save is required.

After the second match the stock route restores the same preset's Stock 3, clock, original hazards and stage cursor/form, reads the persisted preset again, and returns to stock Main. The standalone checkout re-enters the original Training pair, restores the old Save binding and option values, and returns to stock Main on the same boot. `session-checkout.json` identifies the owned Save and final stock screen. After title close, the fixture coordinator restores existing baseline files byte-for-byte and removes the run-owned Save only at its claimed SHA. Retain the terminal inventory and any failed comparison. The return through the stock rules and Training checkout still needs its first native proof.
