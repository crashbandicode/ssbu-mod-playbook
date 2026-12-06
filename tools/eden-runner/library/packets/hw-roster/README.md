# Character Cycles and forms

Configure your controller, capture source and game files using the [console setup and session command](../../../../../docs/CONSOLE-TESTING.md).

Start on Battlefield in offline Training. The setup chooses Pikachu and Link through the stock menus and reads back both fighter kinds. The singleton CPU row checks both returns against the CPU observed at native Training entry before the direct Link pick, using the setup receipt from the same bridge boot. The two original-Ice-Climbers rows leave Training, pick Ice Climbers on character select, then restore the original Pikachu character-select token and Link.

The grey-Mii row needs a roster with Mii Brawler and Mii Gunner available and Mii Swordfighter unavailable. Check the blue CPU picker on your test profile. If Swordfighter is selectable, the cursor will stop at tile 84 and the row will report the difference. The row leaves your saved Mii fighters in place.

Stock Training may assign CPU Link a different costume than the physical procedure. Each CPU form row films Link, picks ordinary CPU Bowser Jr. in his single-costume first group, then applies the target directly. The first Bowser Jr. apply must emit a native CPU c00 event in this boot. Later rows retain that boot-bound event, verify the live Bowser Jr. body again, and require a fresh c00 from c00 event from the target itself. The ordinary Link tile then restores the stock CPU palette.

Use the session coordinator on either backend. Materialize this directory with `tr-smoke/materialize.py --packet`, the approved release source, full commit, NRO digest and card pins. First run the canonical `runner.py dry-run`. For a live test book one guest, use its built-in recorder, and keep the row receipts and movie marks. Each movie cue in `*-take.json` includes UTC and game FPS. System FPS, sample age, emulation speed and frame time are recorded when the running Eden release supplies them. Use these marks and the booked host workload to attribute sub-55 samples. Each entry in `catalog.json` names the corresponding overnight physical procedure and the picture-only claim for review.

| Rows | Input and native evidence | What to read on film |
| --- | --- | --- |
| `form-*` | In the Player or CPU Character grid, X previews, A applies and B returns. Wait for the selected cell. Confirm both fighter kinds with a fresh position request. Same-kind palette changes emit a fresh event with the current build, seat and costume. Pokémon Trainer and Aegis return distinct native member kinds. | Review the initial and wrapped picker, each marked settled body and HUD in the native movie, and the last return to costume 00. Use up to three timed stills. Each first-seen event must match the expected prior and applied costumes. The initial P1 Pikachu and repeated costume 00 rely on their filmed portraits. A successful apply can consume its event even when the row later fails. A new guest is required to repeat a spent first-seen assertion. |
| `cycle-player-enabled`, `cycle-player-numbered`, `cycle-cpu-singleton` | Use a released 88 ms ZL + direction chord. Off holds Mario. On with All gives Donkey Kong. Numbered player steps give Donkey Kong, Link, Ness, then stock Pikachu. The single CPU badge alternates with the same parked original. | The hook grades the two native fighter identities and exact order. Keep the recording for reference. |
| `grey-mii` | On the blue CPU grid, focus Sora and press Right three times with the filmed 88 ms tap. Require tiles 82, 83, 85, 86 and byte-identical settings across focus. Four CPU chords must select Mario, Donkey Kong, Ness, then the independently observed stock CPU while P1 stays Pikachu. Restore the lists and Link. | Confirm the grey Mii Swordfighter has no badge on the blue grid. |
| `cycle-cpu-solo`, `cycle-player-solo` | The hook reads the S setting, confirms both fighter kinds and requires the expected partner on two advancing callbacks for each numbered step. Direct P1 picks must keep the pair. | The hook grades the effect. The recording retains the marked and unmarked cases. |
| `original-climbers-*` | The native partner state changes from pair to solo to pair. The owned All/All route also requires both fresh c04 refresh events. | At `c04-applied`, `c04-solo` and `c04-pair` check the red Nana lead and c04 HUD persist as the slate-blue partner disappears and returns. |
| `cycle-six-preloaded`, `cycle-preload-comparison` | From Samus use ZL + Left for 100 ms. Check the first changed body and a second fenced confirmation. The four-name comparison uses the same actors and starting body with 5/Both and Off, retaining the Ready Fighters value of 8. Start the comparison at Ready 8/8. Record the actual pre-press notice for each following change and classify it as resident, refilling or unconfirmed. | Report press-to-visible and empty frames per change in the original take. The bridge timestamp is an upper bound on observing the changed kind. Only a full-ready change can be compared as resident against its Off twin. |

The 88 ms taps are separate from the neutral 190 ms interval. Precompiled chord durations round up to whole controller frames. The session snapshots the TrainingRooms directory before the first input and restores original settings after title closure. Each row declares its settings footprint. The native game may append first-seen form evidence to events.log. The session restores any original log from the same baseline. Each successful row checks the two fighters and settings after restoring its menu edits.

The four-name preload comparison uses Ready Fighters 8. Report full-resident and refill changes separately with the time of the first changed fighter.


For a visual row, open the row output directory. The `*-take.json` file names its native movie and cue times. The row receipt lists the captured stills, and `catalog.json` gives the expected sequence for that row. Inspect the full movie where the claim concerns transitions or timing. In the verdict, name the cue or movie time, the fighter and what appeared. Record the result against the runner-captured still under that row, using the actual paths and row ID.

```text
python3 tools/eden-runner/runner.py record-read <materialized-rows.json> --out <runner-output> --rows <row-id> --reader <reader> --verdict PASS --text "<timed observations>" --still <row-local-still>
```

Use `FAIL` when the requested render differs. A failed setup, native assertion or custody check keeps its failure receipt.

To grade a cue directly from the native movie, use the same `record-read` command with `--film` and `--at`. The shared guide gives the exact arguments and explains how to find the original. [Record a picture verdict](../../../../../docs/CONSOLE-ROWS.md#record-a-picture-verdict)

The default roster run finishes with `fighters-queued-group-swap`. You can also select that row by name. It sends one Cycle input while a newly selected Ice Climbers group is building. Look for the Loading notice before the press and both Climbers afterward, with CPU Link unchanged. The row pairs these pictures with the native build, queue, attach and swap events.
