# Eggs-ercise

Configure your controller, capture source and game files using the [console setup and session command](../../../../../docs/CONSOLE-TESTING.md).

Training admission measures the active tag's gameplay bindings using physical 155 ms button holds and fenced fighter callbacks. The row reuses a measured button only on the same boot. The packet records the observed bindings in `control-mapping.json`.

Run this family on an admitted offline Battlefield with Pikachu and Link. The same rows and button holds drive both backends. Materialize with `tr-smoke/materialize.py --packet hw-eggs` and the admitted 21-plugin roster, then use the canonical runner. The ordinary session owns the terminal cleanup of `settings.json`. Its original byte snapshot must exist before the first menu edit. Each revision uses a fresh bridge file transfer with length and SHA verification.

| Rows | Read from the game | Review in the row’s original |
|---|---|---|
| eggs-trace | A native grounded Jab, body slots 0 and 1, then only slot 0 after Review removal | Saved first part |
| eggs-selected | Free practice score 0 followed by 1 during one continuous approach to an observed disc | Unselected contact and flash, surviving disc with Wrong increment, selected break with Valid increment |
| eggs-any | Current Any hit setting, unchanged Jab key and a neutral Special point | Grounded Jolt and replacement disc |
| eggs-random | Both recorded Jab keys, Random per target, score 0→1 | Current and successor #N belong to those keys. A repeat is valid. |
| eggs-cpu | CPU target, both native fighter positions and selected Jab point | Earlier wrong contact with score 0, final Valid/Wrong counters |
| eggs-projectile | The same Jolt key −78/0/0 and fenced Link percent on both fresh runs. Off scores 0 and On scores 1. | On each film verify the Jolt contacts Link and the stock HUD shows positive Damage/Combo. The CPU percent may already have reset at its next fence. Verify both accuracy panels |
| eggs-timed | Three full one-minute rounds with that Jolt. On yields a positive score and best, Off finishes 0/0, returning On finishes 0/original best. Each carries Time! and zero remaining frames. | The bridge exports the timer evidence. |
| eggs-cold-set, eggs-cold-read | X saves both the selected Jab/feedback choices and Projectiles Off. Y restores both. A fresh admitted process sees the prior SHA, current and saved fields, five rows without Review, and scores with the original Jab. | Restored selection, numbered cold egg and its valid hit |

Use canonical `record-read` on at most three cue crops per physical procedure. A zero score alone cannot grade a wrong hit, and an input acknowledgement cannot grade a contact. Positioning uses fresh fenced positions and native artwork to aim for the current disc. Every attempt stays in the uninterrupted row recording.

### Grading a saved run

Find the row ID in [the catalogue](catalog.json) and open its named `*-take.json` under `OUT/ROW/`. Open the original movie identified by `source`. For Eden, use the timestamps in `cues_after_first_bytes` with the corresponding `*-1080p-capture.mp4`. For Switch, use the finalized row recording and `marks[].seconds`. Follow the named cues in this run, including the frames just before and after contact. The catalogue gives the required on-screen observations for each physical procedure.

Once every picture clause is visible, record the movie filename, cue times and observations. From `tools/eden-runner`, use a fresh registered PNG from `OUT/ROW.json` as the still. Replace the uppercase arguments with this run’s paths and values.

```text
python3 runner.py record-read MANIFEST --out OUT --rows ROW --reader NAME --verdict PASS --text "MOVIE, CUE TIMES, OBSERVATIONS" --still OUT/ROW/REGISTERED.png
```

Use `--verdict FAIL` when the original clearly shows contrary behavior. If a required target, number or contact cannot be identified, retain `RAN-UNVERIFIED` and say what the movie leaves unresolved. The runner records a machine verdict directly for declared effect checks.

After `eggs-cold-set`, retain its `departure.json` and stop at the row boundary. The session coordinator owns the shared relaunch with settings preserved and read-only Training admission. Run `eggs-cold-admission` to compare SHA at native Main before any Training menu edit and again after entry. Continue `eggs-cold-read` in the same evidence directory and its new boot. A mismatch in the first settings read or the boot identity requires setup correction before additional input. At terminal cleanup, close the game, restore the session-owned baseline files and verify their hashes and listings.

### Live disc reset

For EF-FS-14, start with L+R+A Reset enabled. The Random procedure can leave its scored two-jab disc game running for this row. From idle, the reset row uses the same recorded jab parts and physical contact procedure to earn its own point. Verify live disc score 1, then play the shared `reset-lra` segment once. Its original SHA-256 is `54e917aa28b0af97505e73a53fa991d3f79ed597b79ae8bc07f364c5fc6dbdd7`. L precedes L+R+A by one frame and neutral follows four frames later. Verify the new disc, score 0, advancing native observations and the unchanged settings hash. Stop through the menu, confirm idle, and verify the admission inventory on closed-profile checkout. For a combined Random/reset read, enter from idle so all three observations come from `live-disc-reset-take.json` and its original movie. At the settled floor-egg cue, read the initial #N at Eggs 0 (`first_capture` in `reset.json`). At “settled successor at one point”, read the next #N and Eggs 1 (`next_capture`). Both numbers must belong to the two saved jab selections. After the chord, the runner waits the same 202 advancing fighter frames used for other Pop up spawns, rechecks live disc score 0 and marks “settled disc at zero after L+R+A”. Read the newly visible #N and Eggs 0 (`reset.new_disc`). Repeated numbers are valid. If this row inherits a live point, its movie covers the reset only.

### Juggler

The two Juggler rows use the same Battlefield Training admission and physical pad on either backend. Each keeps the current CPU as Link, uses 10 attempts, and compares the complete settings bytes and both starting positions at the end.

| Row | Input and required result | Historical physical procedure |
| --- | --- | --- |
| juggler-landed | With CPU 9, place Link at (0, 65), 60%, and Pikachu at (0, 0). Advance Preview with A for 88 ms, then release the pad. The first landing must finish attempt 1 with zero hits and positive airtime. Replay the registered L+R+A chord and read Ready with attempts and hits both zero. | v051-juggler |
| juggler-hit | Choose CPU 1. Place Link at (0, 28), 60%, and Pikachu at (−1, 0). In an early live attempt hold the measured Jump button for 155 ms. Start the 60 ms mapped Attack 77 ms after Jump begins. Require the same attempt to show increased native hits and Link damage above 60%. Return the wizard to the original card geometry and restore the CPU level. | v051-juggler-hit |

Both rows read wizard coordinates, Ready, attempts and hits from tr.practice. Fenced position reads identify the two fighters, floor/air state, damage and restored poses. The scorer does not export the attacking hitbox. Review the native Preview and landed or strike captures from the marked movie. The 0.5.1 physical control used X then A on its active tag. The runner measures the active buttons again on the rehearsal boot.

To grade a cue directly from the native movie, use the same `record-read` command with `--film` and `--at`. The shared guide gives the exact arguments and explains how to find the original. [Record a picture verdict](../../../../../docs/CONSOLE-ROWS.md#record-a-picture-verdict)
