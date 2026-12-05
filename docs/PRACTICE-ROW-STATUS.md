# Practice and roster row status

These results cover TrainingRooms `22126d5dd` on Eden, including setup and restore. Use the row IDs with the packet names below. Of 67 rows, 59 passed. Four require a console, two need a visual judgment, one exposes a known product defect, and one could not be repaired in two rounds. Three roster passes have a separate diagnostic-log limitation recorded below.

## Eggs-ercise and Juggler

Packet `hw-eggs` · 15 rows

| Row | Eden result | Observation |
| --- | --- | --- |
| `eggs-training` | PASS | Enter Training for the practice game. |
| `eggs-admission` | PASS | Enter the Eggs-ercise session. |
| `eggs-trace` | PASS | Select both recorded jab hitboxes, then remove one. |
| `eggs-selected` | PASS | The outer jab leaves the disc intact. The selected inner jab scores. |
| `eggs-any` | PASS | A neutral special scores with Any hit. |
| `eggs-random` | PASS | Store two jab hitboxes and advance the target assignment. |
| `eggs-reset` | needs a person | The score returned from 1 to 0. The film does not show the number on the next disc clearly enough to identify it. |
| `eggs-cpu` | PASS | The selected jab scores against the CPU target. |
| `eggs-projectile` | PASS | Thunder Jolt damages the CPU in both cases and scores only with Projectiles On. |
| `eggs-timed` | PASS | Run the clock out and compare bests across two filter settings and a return to the first. |
| `juggler-landed` | PASS | The CPU lands at 60% with zero hits. Retry resets the attempt. |
| `juggler-hit` | PASS | The hit count and CPU damage rise during the same airborne attempt. |
| `eggs-cold-set` | PASS | Save defaults and reload the selected jab. |
| `eggs-cold-admission` | PASS | Re-enter Training after the cold restart. |
| `eggs-cold-read` | PASS | The saved settings hash survives a restart and the retained jab scores. |

## Hitbox choice and moving targets

Packet `hw-hitbox-choice` · 13 rows

| Row | Eden result | Observation |
| --- | --- | --- |
| `training` | PASS | Enter Training for Break the Targets. |
| `choice-cold` | PASS | Cold menu focus wraps back to Record Trace. |
| `choice-jab` | PASS | Record a jab, review both hitboxes, remove one and confirm Clear all. |
| `moving-prepare` | PASS | Prepare the moving target and its stationary spare. |
| `moving-selected` | PASS | The selected jab scores on the moving target. Neutral special leaves it intact. |
| `moving-any` | PASS | Neutral special completes the course under Any hit. |
| `moving-feedback-floor` | needs a person | With feedback Off the target stayed intact and the banner stayed hidden. The film does not show that the projectile touched that target. |
| `moving-restore` | PASS | Restore the moving-target setup. |
| `choice-thunder-record` | PASS | Select early and late Thunder, then remove the late hitbox. |
| `choice-thunder-top` | PASS | The early Thunder hitbox clears the upper target. |
| `choice-thunder-any` | PASS | Late Thunder clears the middle target under Any hit. |
| `choice-thunder-wrong` | PASS | The same late hit leaves the middle target intact under the early-hit requirement. |
| `choice-restore` | PASS | Restore the choices, active draft and starting pose. |

## Recordings, playback and drills

Packet `hw-recordings` · 11 rows

| Row | Eden result | Observation |
| --- | --- | --- |
| `recordings-training` | PASS | Enter Training for the recording tests. |
| `recording-popup-roles` | PASS | Open the role popup, switch both ways and restore the starting role. |
| `recording-player-take` | PASS | Record a walk and jabs in the player role. |
| `recording-player-replay` | PASS | Check early stop and damage across repeated playback. |
| `recording-cpu-take` | PASS | Record three taunts on the CPU seat while retaining the player recording. |
| `recording-mash-interrupt` | PASS | Interrupt CPU playback with a hit and verify its return to idle. |
| `recording-joint` | PASS | Play the player and CPU actions together and observe damage. |
| `recording-chain` | console-only | Submitting the chain name closed the Eden keyboard without writing the named macro. |
| `recording-live-combo` | console-only | Submitting the combo name closed the Eden keyboard without writing the named combo. |
| `recording-combo-grade` | console-only | The drill needs the named combo file from recording-live-combo. |
| `recording-mismatch` | PASS | Exercise Cancel, Keep and Switch in the fighter mismatch prompt. |

## Roster, forms and cycles

Packet `hw-roster` · 28 rows

| Row | Eden result | Observation |
| --- | --- | --- |
| `roster-training` | PASS | Enter Training for the roster tests. |
| `form-byleth-p1` | PASS | P1 Byleth picker wrap and applied costumes c00, c01. |
| `form-corrin-p1` | PASS | P1 Corrin picker wrap and applied costumes c00, c01. |
| `form-hero-p1` | PASS | P1 Hero picker wrap and applied costumes c00, c01, c02, c03. |
| `form-ic-cpu` | PASS | The CPU picker wrapped to Popo. The purple c00 pair changed to red c04 and returned to purple with the matching HUD. |
| `form-ic-p1` | PASS | P1 Ice Climbers picker wrap and applied costumes c00, c04. |
| `form-inkling-p1` | PASS | P1 Inkling picker wrap and applied costumes c00, c01. |
| `form-koopalings-p1` | PASS | P1 Bowser Jr. picker wrap and applied costumes c00, c01, c02, c03, c04, c05, c06, c07. |
| `form-olimar-cpu` | PASS | CPU Olimar picker wrap and applied costumes c00, c04. |
| `form-olimar-p1` | PASS | P1 Olimar picker wrap and applied costumes c00, c04. |
| `form-pikachu` | PASS | P1 Pikachu picker wrap and applied costumes c00, c06. |
| `form-pikachu-cpu` | PASS | CPU Pikachu picker wrap and applied costumes c00, c06. |
| `form-pokemon-p1` | PASS | The shared picker wraps, each form changes the player fighter and the CPU stays the same. |
| `form-pyra-p1` | PASS | The shared picker wraps, each form changes the player fighter and the CPU stays the same. |
| `form-robin-p1` | PASS | P1 Robin picker wrap and applied costumes c00, c01. |
| `form-steve-p1` | PASS | P1 Steve picker wrap and applied costumes c00, c01, c06, c07. |
| `form-villager-p1` | PASS | P1 Villager picker wrap and applied costumes c00, c01. |
| `form-wii-fit-p1` | PASS | P1 Wii Fit Trainer picker wrap and applied costumes c00, c01. |
| `cycle-player-enabled` | known product defect | On TrainingRooms `22126d5dd`, the first All-list cycle selects the current fighter again. [First-press fix, 58f3fa002](https://git.syntaxbyexample.com/intpa/TrainingRoomsForUltimate/commit/58f3fa002bd931fa30ebce6b7010c8ec29e18f38) |
| `cycle-player-numbered` | PASS | Donkey Kong, Link and Ness cycle back to the original Pikachu. |
| `cycle-cpu-singleton` | PASS | CPU Pikachu returns to the parked Donkey Kong twice. |
| `grey-mii` | console-only | The tested console has Brawler and Gunner with Swordfighter disabled. The available Eden saves do not provide that grid. |
| `cycle-cpu-solo` | PASS | The marked CPU step showed one climber and the unmarked step showed the pair. Log continuity was not certifiable because the log rotated past the row window. |
| `cycle-player-solo` | PASS | Direct selection kept the pair. The marked player step showed one climber and the unmarked step restored the pair. Log continuity was not certifiable because the log rotated past the row window. |
| `cycle-six-preloaded` | PASS | All six CPU successors appeared. P1 stayed Pikachu. |
| `cycle-preload-comparison` | not repaired after two rounds | After returning to Samus, the final run showed `Loaded 8/9 (1 waiting for memory)`. Neither run reached a fresh, zero-cold `Ready 8/8` before the first timed press. |
| `original-climbers-visible` | PASS | The original c04 lead and HUD persisted through pair, solo and pair. Log continuity was not certifiable because the log rotated past the row window. |
| `original-climbers-owned` | PASS | The red c04 lead and HUD persist through pair, solo and pair. |
