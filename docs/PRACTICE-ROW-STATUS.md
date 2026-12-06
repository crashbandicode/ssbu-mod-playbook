# Practice and roster row status

The original 67 rows include setup and restore. The v0.5.2 and v0.5.3 rechecks have separate tables below. Results are from TrainingRooms `22126d5dd` except for the combined Eggs reset, verified on v0.5.2 (`8023a6f1`). Use the row IDs with the packet names below. **PASS (machine)** means the runner can decide the row from its checks. **PASS (graded)** means a reader confirmed the remaining claim in the recording. Eden has 18 machine passes and 39 graded passes. Four rows require a console, four hit known product defects and two remain unrepaired. All 67 await the shared Switch session.

### Record a visual verdict

Open the packet receipt `out/ROW-ID.json` and find the named capture under `captures`. Its `file` is in `out/ROW-ID/`. For motion or a comparison across time, open the native MP4 in the same directory and use the matching cue in its take JSON. The observation beside each row says what to check. The packet guides give the full criteria. [Eggs and Juggler](../tools/eden-runner/library/packets/hw-eggs/README.md) · [Hitbox choice](../tools/eden-runner/library/packets/hw-hitbox-choice/README.md) · [Recordings](../tools/eden-runner/library/packets/hw-recordings/README.md) · [Roster](../tools/eden-runner/library/packets/hw-roster/README.md)

When the native gates pass and the row says `RAN-UNVERIFIED`, use `record-read` to record what you saw. Replace the paths, row ID and times with values from the run. For up to three cues in the same movie, repeat `--at`. Use `--verdict FAIL` if the film contradicts the claim. For a registered screenshot, replace `--film ... --at ...` with `--still PACKET/out/ROW-ID/REGISTERED.png`. The receipt keeps the reader, evidence and observation alongside the original result. [Record a picture verdict](CONSOLE-ROWS.md#record-a-picture-verdict)

```text
python3 tools/eden-runner/runner.py record-read PACKET/rows/rows.json --out PACKET/out --rows ROW-ID --reader "Your name" --verdict PASS --text "What appeared at the cue" --film PACKET/out/ROW-ID/FILM.mp4 --at SECONDS
```

## TrainingRooms v0.5.3

These rows ran on Eden with the v0.5.3 release file (`a0ce2f68`). Each grade applies to the attempts listed in its row. Rows 58 and 87 last flew at playbook `3d301f39`; rows 7 and 79 last flew at `ae9e785d`. The timing and tether grades describe the recorded flights. Their revised checks await a confirming flight.

| Feature and row | Eden | Switch | Attempt, wall time, captured FPS, encoder drops | Observation |
| --- | --- | --- | --- | --- |
| 7 · `frame-advantage-on-shield` | PASS | Not yet run | First 193.49 s, 59.30 FPS. Confirmation 181.93 s, 59.85 FPS. | The first input gave a Jab. The confirming film shows Mario’s forward tilt at −52 on shield (33.856 s), forward smash at −88 (43.400 s), and neutral air at −144 (51.500 s). Both fighters stayed at 0.0%. Native fighter reads identify each move and shield contact. |
| 58 · `cpu-fixed-seats` | Not repaired after two rounds | Not yet run | First 36.65 s, 54.64 FPS. Second 114.48 s, 32.11 FPS, 0 drops. | The saved cycle named Mario and Donkey Kong. The new seats held Samus and Dark Samus. The row restored the original pair and settings. Its readback did not establish which pair the planner had published before stock Pause. Guest pace fell to 11.98 FPS during recovery. |
| 79 · `fighters-cycle-warmup` | Not repaired after two rounds | Not yet run | First 228.52 s, 41.01 FPS. Second 252.87 s, 59.97 FPS, 0 drops. | With demand 6 and capacity 7, adding Donkey Kong changed the saved order to Mario, Link, Donkey Kong. The HUD still read Ready 6/6 before Cycle. The full-capacity arm was unflown. The first take shared its host with another guest; the cause of its lower capture rate was not isolated. |
| 87 · `deluxe-menu-input` | Not repaired after two rounds | not yet run: needs registered console pictures | First 17.46 s, 58.88 FPS. Second 22.26 s, 51.49 FPS, 0 drops. | In the second take, Window Options was still visible at 12.4 s and Recording stayed closed. One further L+R+Down during cleanup closed Window Options. The check needs to identify the hidden state before testing the shortcut. Guest pace at the Performance cue fell to 16.11 FPS. |
| 93 · `input-delay-frames` | Not repaired after two rounds | Not yet run | First 5.62 s, 56.47 FPS. Repair 43.39 s, 39.00 FPS. Confirmation 47.61 s, 48.75 FPS. Zero encoder drops in all three. | At normal speed the extra delay was between −12 and 36 game frames. The row restored the original setting of 0. Measuring an 18-frame delay at both speeds still needs a game-frame count tied to the input and the action. Capture pace varied and its cause was not isolated. |
| 94 · `fast-fall-delay-frames` | PASS | Not yet run | First 368.01 s, 51.12 FPS, 12 drops. Confirmation 349.51 s, 52.72 FPS, 0 drops. | Link flashed and dived later after the apex at 10 than at 0. At x1 the apex and flash were 51.59/51.69 s and 108.06/108.29 s. At quarter speed they were 156.24/156.69 s and 200.64–200.67/201.67 s. Guest pace varied from 47.98 to 55.01 FPS at the cues. |
| 97 · `dodge-staling-reset` | Not repaired after two rounds | Not yet run | First 155.62 s, 50.16 FPS. Repair 147.28 s, 57.83 FPS. Confirmation 150.58 s, 49.98 FPS. Zero encoder drops. | Every Off sample showed Spot Dodge (73 in the repair, 72 in confirmation). No transition was available to time. The On comparison and return to the native reset positions remain unverified. The final Off cue reported 42.98 guest FPS. |
| 103 · `samus-tether-lifetime` | Not repaired after two rounds | Not yet run | First 195.24 s, 59.45 FPS. Repair 188.55 s, 59.78 FPS. Confirmation 145.66 s, 53.27 FPS. Zero encoder drops. | The earlier film showed the displayed tether disappearing between two captured images. In confirmation the row could not verify the mash trigger setting after closing the menu. It recorded no grab or pull, so removal on the first advanced game pose is unverified. No game-speed cue preceded the setup failure. |

### Displays and Grid CPU on v0.5.3

The XPS ran these seven rows in one Training session on published v0.5.3 with 21 plugins. Four display comparisons were graded from their registered Eden recordings. Air Dodge was graded from the native fighter samples. All seven await a shared Switch run.

| Row | Eden | Wall time | Captured FPS | Encoder drops | Observation |
| --- | --- | ---: | ---: | ---: | --- |
| `display-hud` | PASS (graded) | 24.72 s | 59.93 | 0 | The portraits, percentages and pointers are visible at 1.0 s, absent at 7.4 s and back at 13.5 s. The Training panel and top strip stay visible. |
| `display-reset` | PASS (graded) | 48.68 s | 54.3 | 0 | Link has 1.7% damage beside Pikachu at 22.2 s. At 25.8 s both fighters are back on their platforms at zero damage and both strip lanes are empty. |
| `display-hit-hurt-grab` | PASS (graded) | 170.01 s | 56.54 | 0 | Grey hurtboxes and a pink-red jab appear at 29.78 s, a violet grab with grey own-body hurtboxes at 33.68 s, and ordinary fighter colours at 48.15 s. The grab whiffs. A successful hold and the exact first and last active frames remain untested. |
| `display-fireball` | PASS (graded) | 157.43 s | 55.58 | 0 | At 24.05 and 24.15 s a pink disc travels with Mario’s fireball. At 35.11 s the Off trial shows the stock orange projectile. |
| `display-ganondorf` | Not repaired | 211.31 s | 59.94 | 2 | Both Up Tilts whiffed from the same settled positions. Four sky-blue discs are visible with the display On at 29.95–31.25 s and absent at 49.95 s with it Off. The separate olive area and white direction marker remain unverified. |
| `cpu-air-dodge` | PASS (machine) | 298.19 s | 59.96 | 0 | The matching Up Smashes raised CPU damage from 40% to 57.64% in both trials. The first sampled Up Air Dodge was 7.79 world units higher than Neutral. The row restored stock damage to zero. |
| `cpu-di` | Not repaired | 252.10 s | 59.97 | 0 | The first Default and Up launches both took Mario from 80% to 98.64548%. The last sampled damage-flight positions differed by 10.14 horizontal units. The matched-progress check stopped the row before pairs two and three. The blue marker received no grade. |

The reset recording captured 54.30 FPS while both game-speed reads were about 60 FPS. The cause of that capture-rate difference was not isolated.

Packet `c9e98a6` used manifest SHA-256 `b0598b99e4f4b77652b0a0a04a11a71e5ee1647bf334ab8cf2df28f98abbeb0f`. The receipt digests below refer to the final row records.

| Row | Original MP4 SHA-256 | Row receipt SHA-256 |
| --- | --- | --- |
| `display-hud` | `0980a54846290a05d99a58747da53384a2e09c51001db262313eee96476d7275` | `b359172bf03bd93982fe4da1221d4d64945724aa0e24c10fb47bbf8d4cb53e45` |
| `display-reset` | `9475e49a9a9e3dc850fa18bed941865b86a497c275a5ef9e07ff8c854f88d556` | `50af0dd0d2933d7e2d6e7aeb5d50df10e93695625129f258346146f95122d003` |
| `display-hit-hurt-grab` | `c90a7e2bb07d4057dab229bf9cba9d2bf0b02ffaf740b09a17a7c1e81a9b0a16` | `d6f5d622f58fa2e652f70bcd9bf63b2c24b88c0665288b74def724bc42d83155` |
| `display-fireball` | `282d89a7b3a6977d864ac67d4982fae319035dba5bde9ca3ee46d5b8f1a750f5` | `a1b9b9f4ce1855f68fb438ab26ac5a3096a549eda6d6d1f761dff0b42d28c940` |
| `display-ganondorf` | `d73549ec90db1bc93daf70caaf0e325ba7273d3b54ae9f59e43dccf4394b7eb8` | `b1b6c1dd2ea88dde8f2cabb4739f1a681bf06efb766532d77f9d068fcf42372b` |
| `cpu-air-dodge` | `7a14c7eb021a2dfe5e19b583072fee725512e3b463ad63a13ab833f6812b568e` | `226a1b32df56dd2f3a491ab2dc9c276b71fff8f1f2ec72a87cbfa64b87f99433` |
| `cpu-di` | `fb9967983c410f68ee07d44333860620b8a6b97bebdf48361564717b5023ea69` | `f3eb40f439dbde7b478266f6bd1d9b89c5018c1012f82a7017c5ac8d00126b4f` |

### CPU behaviour on v0.5.3

The seven `hw-cpu-vis` rows ran on Ally on 2026-12-06 with published TrainingRooms v0.5.3 (`a0ce2f68`), published Windows Eden (`c651c88f`) and Bridge `45d142da` (NRO SHA-256 `82a50521abd3d5178158d5c162234c13c23350b0938c7f44cf083cabbbfcc00b`). The run used the full lineup of 21 plugins and 599 assets. All seven first attempts cleared the native gates, the independent reader graded six original MP4s and the runner decided Throw. Every recording reported zero encoder drops. The run restored its baseline when it stopped.

| Row | Eden | Switch | Wall time and captured FPS | Observation |
| --- | --- | --- | --- | --- |
| `cpu-hitstun-followup` | PASS (graded) | Not yet run | 116.40 s, 59.02 FPS | Pikachu's jab lands at 45.793 s. Link leaves the platform at 45.918 s and extends his leg in Neutral Air at 46.043 s. The native events occur in that order at normal speed. |
| `cpu-always-dodge` | PASS (graded) | Not yet run | 84.11 s, 59.97 FPS | Link spot dodges in place at 23.537 s, stands upright at 23.912 s and spot dodges again at 24.162 s. Both fighters stay at 0%. The native sample spans 439 frames. |
| `cpu-close-jump` | PASS (graded) | Not yet run | 78.67 s, 59.98 FPS | Link idles on the far platform at 22.128 s. Pikachu approaches without attacking at 25.606 s. Link jumps separately above the right platform at 26.326 s. Both fighters stay at 0%. |
| `cpu-sdi` | PASS (graded) | Not yet run | 112.60 s, 60.00 FPS | After ten jab inputs in each arm, the High Out arm gains 15.39 units of separation versus 10.00 with No SDI. Initial gaps were 11.27 and 11.77 units, respectively, and first contact dealt 1.764% in both. The recording shows contact in both arms, with final HUD damage of 4.0% and 8.1%, respectively. The grade covers the observed gap after the input series. |
| `cpu-throw` | PASS (machine) | Not yet run | 186.94 s, 59.91 FPS | The first catch sample (frame 48592) and first back-throw sample (48649) are 57 game frames apart, within the 54–72-frame window the runner checks. The film shows the jab, hold and backward launch. The registered still shows the later KO burst. |
| `cpu-falling-aerial` | PASS (graded) | Not yet run | 134.17 s, 59.99 FPS | Both jabs deal 1.7%. Link performs Neutral Air on the rise at 37.903 s. With Falling enabled he reaches the apex upright at 59.715 s and extends his leg on descent at 59.965 s. The first native Neutral Air sample is 25 game frames before the sampled apex in control and five frames after it with Falling enabled. |
| `cpu-in-drift` | PASS (graded) | Not yet run | 143.37 s, 59.99 FPS | After matched 1.7% jabs, Link's control Forward Air stays to Pikachu's right at 38.700–39.200 s. With In enabled he crosses to Pikachu's left by 63.919 s. The native lateral displacement is 0.00 units in control and 15.03 toward Pikachu with In. |

The SHA-256 of the exact materialized `rows.json` was `93a1e247171b9b4a38c2ef5d438cbe69a22535d4eb69f78a6ba1a3fdf2b6f9f1`. The packet used the CPU helpers from playbook commit `b0b97f5d15b8c65a145bfac642cad11464e6bfaf`. The runner recorded the combined input digest `750d07d28561251bfae1a8f8d1849281676ce28469571d922f4760439eddc3fb`. Settings and speed restoration have since changed. The grades in the CPU table describe that flight.

| Row | Original MP4 SHA-256 | Final row receipt SHA-256 |
| --- | --- | --- |
| `cpu-hitstun-followup` | `8ca59cb4ba40eeeb566dc096084f04997f14debc43c405ac4a0b2792695e13d7` | `e4eac4f81f59503a03eb3f64eb7978adb090c84f0d4bfa62b84ffa375f26003a` |
| `cpu-always-dodge` | `8d52d236a6322964628a9f1958da2a87874afee38871c6ce5d93e1dd6f6021e6` | `e38fcd394066625597694a832a0f65b2fc8701a2096c44209b4f2d8b71e3859a` |
| `cpu-close-jump` | `26e6774cc43893a19781eb75b789702b71447c3c3fe112a3e2644310fae5d5f2` | `8f0d10123d781376525924504b25de02603ab125c1a53511c51cda3ebec7a8be` |
| `cpu-sdi` | `a5ea9f683a19a33483fe2be7a89a09a63a349204d1c0b469ee55a3ae8845b9af` | `01398bd3784834b2eb7d3511593a4fcdacbda667a716838984e920c594ad8998` |
| `cpu-throw` | `aaf4f4336de0ebfb01aac0d70f741b3dda46571fe7b9d56870c75dae98f36e26` | `79b8806e4e664bb7c16c8dc3347c8851c051f5257a52ed59786b14d02fbbf1dc` |
| `cpu-falling-aerial` | `0b285ed319400af51a5e17d0a40fce99fde3573d873e8434c338197e06e72101` | `48676c2f4253e6ddbaf6a2199d5e26b833d12addcc9e4770b4fea2beb0cd3539` |
| `cpu-in-drift` | `92143de7d102ffbb365fea16a92bcc69b697c0fa4b232a10696042770357520b` | `b889f928a387b4333afd40729fa8bdfb49ca5d67631feeb2fd6d706529b09812` |

### Stock Training effects on v0.5.3

Published TrainingRooms v0.5.3 (`a0ce2f68`), published Windows Eden (`c651c88f`), Bridge (`45d142da`) and Tile Cursor v0.2.2 (`fdea3384`) ran with all 21 plugins and 599 assets. The flight used playbook `bd78f6da1d02464e690b05281c5af9ce9caaf631` and materialized `rows.json` SHA-256 `25864a3b607fe01103f86af39b67b99395b78226da5697edafab2ddd696f8fab`.

| Feature and row | Eden | Switch | Observation |
| --- | --- | --- | --- |
| 108 · `display-taunts-kirby-copy` | Not repaired | Not yet run | The first attempt refused the saved 90-entry native hat order. After correcting that check, the second attempt entered with Kirby and Falco and the focused Taunts row reported `[OFF]`. Its observer stopped before the Copy chord or either Up input. The original Taunts setting and Battlefield Pikachu/Link were restored. |
| 95 · `stock-training-stage-rotation` | Not repaired | Not yet run | The independent row opened Lobby Stages. The acknowledged native reply stayed on Fighters & Stages, went one level deeper and selected cell 0. Its observer stopped before enabling rotation or choosing Small Battlefield. The Small and Big Battlefield entries remain unverified. |

Both observers now check the native replies above and pass focused regressions. The corrected checks await a live run. Guarded Down verified the original settings bytes. The original films and terminal receipts document the setup and refusals.

| Row | Original MP4 SHA-256 | Terminal row receipt SHA-256 |
| --- | --- | --- |
| `display-taunts-kirby-copy` | `c5ca3e7d30d286562bbf146956be7cb58b59cb718ac74859b9a1e231df3c941f` | `fd0191c2027833b4578428c2189358dc857219f18bb112220dd57be7813732c6` |
| `stock-training-stage-rotation` | `9b2640a0b2a7f09d3e3eb92351aef6c0beb4181fda6b97eac5706c165dfcf95e` | `e4d175407aab5d2392947fcbd157221fc811096bf590fb610cbb0ae8633395a2` |


### Training speed and stopwatch

The speed packet ran on the v0.5.3 release file (`a0ce2f68`). [Training speed packet](../tools/eden-runner/library/packets/hw-training-speed/README.md)

| Feature and row | Eden | Switch | Row wall time, captured FPS, encoder drops | Observation |
| --- | --- | --- | --- | --- |
| 81 · `training-speed-rates` | PASS (machine) | Not yet run | 17.28 s, 60.00 FPS, 0 drops | With Pikachu and Link on Battlefield and the speed popup closed, the CPU counter advanced by 152 in 2.473 s at x1 (61.46 callbacks/s), 96 in 2.411 s at 2/3 (39.82/s) and 74 in 2.415 s at 1/2 (30.64/s). The two slowed rates were 64.8% and 49.9% of x1. These intervals use the timestamps on the original counter replies. A low-priority test suite overlapped the measurement. At x1 the game reported 60.04 FPS, within 2.4% of the measured callback cadence. The original x1 choice was restored. `training-speed-rates-1080p-capture.mp4` |
| 83 · `training-speed-stopwatch` | PASS (graded) | Not yet run | 14.37 s, 59.91 FPS, 0 drops | The six registered stills and matching closed-popup film cues show the stopwatch at 2/3 (2.284 s), 1/2 (3.546 s), 1/4 (4.779 s), 1 Frame (Press ZL, 6.012 s) and x1.5 (8.363 s). At x1 (9.579 s), the damage HUD remains visible and the stopwatch is absent. The original x1 choice was restored. `training-speed-stopwatch-1080p-capture.mp4` |

## TrainingRooms v0.5.2

The #74 result comes from the confirming flight of the revised procedure. Two earlier flights on the old procedure failed, including the 66.82 s attempt. Other times in this table come from the original v0.5.2 runs.

| Ledger feature | Row | Eden | Switch | Wall time | What to look for |
| --- | --- | --- | --- | ---: | --- |
| 5 | `strip-held-direction` | Graded PASS | Not yet run | 8.86 s | The 14-frame action and Down marks hold their columns at 2.35 and 3.35 s. Right shifts the action left and appears in the newest columns at 3.64 s. |
| 27 | `recording-file-indicators` | Graded PASS | Not yet run | 13.35 s | The library shows its save and macro counts, the linked-start marker and the open macro’s name and controls. |
| 28 | `recording-file-active` | Machine PASS | Not yet run | 21.15 s | Left and Right change the open file’s Player 1 assignment. Cleanup restores the original active IDs. |
| 35 | `recording-missing-start` | Machine PASS | Not yet run | 22.49 s | Playback reports the missing start save. Player 1 stays at the displaced position throughout the sampled playback. The CPU stays at its original position. |
| 36 | `recording-first-reminder` | Machine PASS | Not yet run | 49.62 s | The first Record shows the shortcut reminder. Repeat Play leaves the reminder hidden and the seen flag persists. |
| 74 | `cpu-level-entry` | Graded PASS | Not yet run | 81.85 s | The revised row on v0.5.2 shows stock Lv.3 at 24.929 s and the TrainingRooms Lv.9 notice at 32.137 s. The same mismatch produces no repeat in samples spanning 97 frames. |
| 86 | `deluxe-strip-speed` | Graded PASS | Not yet run | 7.21 s | The strip stays visible on both Deluxe chords, the speed picker stays closed, and Deluxe Player Info appears at 3.50 s. The TrainingRooms speed reads x1 before and after. |
| 109 | `swap-capacity-help` | Graded PASS | Not yet run | 75.40 s | With two Ready Fighters, the Swap groups help says Trainer needs three free fighters and Aegis needs two (32.888 s). Opening the list puts the cursor on PT / Aegis groups after four Down presses (35.853 s). |

## TrainingRooms v0.5.3 recording rows

| Ledger feature | Row | Eden | Switch | Wall time | What to check |
| --- | --- | --- | --- | ---: | --- |
| 44 | `recording-combo-connections` | Visual PASS | Not yet run | 16.83 s | The Kirby link showed release, ↑→ A and release. Its ↑→ drift appeared separately. |
| 46 | `recording-other-fighter` | Not repaired after two rounds | Not yet run | 76.63 s / 98.54 s | Luigi hit Link at 9.867194 units. Drill selected the Mario combo with Ask On. With no intervening input, the file page was still open 872 frames later and B returned to the list. Product finding, fix in progress: the expected question did not appear. The row sampled a single immediate still. It did not reach Keep or the two-jab grade. |
| 49 | `recording-drill-footer` | Visual PASS | Not yet run | 15.56 s | The footer changed from the Mario jab link to “Recorded on Kirby” and the complete Kirby jab-to-side-tilt link. |
| 70 | `recording-edit-placement` | Not repaired after two rounds | Not yet run | 43.07 s / 55.18 s | The first run stopped on a closed-menu role read. On the repaired row, one left step moved P1 from (−40, 24.129) to (−41, 24.119). The grounded Y change stopped the row before writing the Save. |

## Eggs-ercise and Juggler

Packet `hw-eggs` · 14 default rows and one named variant

| Row | Eden | Switch | Observation |
| --- | --- | --- | --- |
| `eggs-training` | PASS (machine) | not yet run | Enter Training for the practice game. |
| `eggs-admission` | PASS (machine) | not yet run | Enter the Eggs-ercise session. |
| `eggs-trace` | PASS (graded) | not yet run | Review shows both saved jab hitboxes, then only the retained slot after the removal. `eggs-jab-trace-1080p-capture.mp4` |
| `eggs-selected` | PASS (graded) | not yet run | The unselected jab flashes Wrong and leaves the same disc at 0. The selected jab breaks it and raises Valid to 1. `eggs-same-disc-1080p-capture.mp4` |
| `eggs-any` | PASS (graded) | not yet run | Neutral special reaches the disc and raises the score under Any hit. `eggs-any-special-1080p-capture.mp4` |
| `eggs-random` | PASS (graded) | not yet run | variant, not in the default run. Represented by `eggs-reset`. Read the initial disc and the successor after scoring. Each number belongs to the two saved jabs and the number may repeat. `eggs-two-random-1080p-capture.mp4` |
| `eggs-reset` | PASS (graded) | not yet run | At 127.112 s the disc shows #1 at zero. At 133.494 s its successor shows #0 at one point. At 139.758 s the reset disc shows #0 at zero. `live-disc-reset-1080p-capture.mp4` |
| `eggs-cpu` | PASS (graded) | not yet run | The unselected jab increases Wrong at score 0. The selected jab raises Valid and scores on the CPU. `eggs-cpu-jab-1080p-capture.mp4` |
| `eggs-projectile` | PASS (graded) | not yet run | Jolt hits Link in both halves. With Projectiles Off the score stays 0 and On, it reaches 1. `eggs-jolt-pair-1080p-capture.mp4` |
| `eggs-timed` | PASS (machine) | not yet run | The native Time! notice and zero remaining frames ended all three rounds. The selected filter retained its first best and the alternate filter kept its own zero. |
| `juggler-landed` | PASS (graded) | not yet run | Compare Preview with the landed result: CPU starts airborne at 60%, lands with zero hits, and Retry returns Ready. `juggler-neutral-retry-1080p-capture.mp4` |
| `juggler-hit` | PASS (graded) | not yet run | P1 strikes airborne Link and the hit count and damage both rise in the same attempt. `juggler-airborne-hit-1080p-capture.mp4` |
| `eggs-cold-set` | PASS (graded) | not yet run | After reloading, Review Trace shows the restored jab selection. `eggs-save-defaults-1080p-capture.mp4` |
| `eggs-cold-admission` | PASS (machine) | not yet run | Re-enter Training after the cold restart. |
| `eggs-cold-read` | PASS (graded) | not yet run | After restarting, the numbered egg breaks and the HUD reads Valid 1. `eggs-cold-no-review-1080p-capture.mp4` |

## Hitbox choice and moving targets

Packet `hw-hitbox-choice` · 13 rows

| Row | Eden | Switch | Observation |
| --- | --- | --- | --- |
| `training` | PASS (machine) | not yet run | Enter Training for Break the Targets. |
| `choice-cold` | PASS (machine) | not yet run | Native focus traversed both cold menu actions and wrapped to Record Trace. |
| `choice-jab` | PASS (graded) | not yet run | Review shows the two jab entries, one after removal, then the second-Y clear confirmation and empty state. `jab-record-review-clear-1080p-capture.mp4` |
| `moving-prepare` | PASS (machine) | not yet run | Prepare the moving target and its stationary spare. |
| `moving-selected` | PASS (graded) | not yet run | Jolt leaves moving T1 intact at Wrong 1. Jab removes only T1. Valid 1, Wrong 1 and 50% appear. `moving-selected-contact-1080p-capture.mp4` |
| `moving-any` | PASS (graded) | not yet run | Jolt reaches moving T1 and its spare and the course finishes 2/2 under Any hit. `moving-any-contact-1080p-capture.mp4` |
| `moving-feedback-floor` | not repaired | not yet run | The Off take showed an intact T1 and no banner, but overlap with Jolt was not visible. A passing take must show contact with T1 in both Off and On. `moving-feedback-floor-1080p-capture.mp4` |
| `moving-restore` | PASS (machine) | not yet run | Restore the moving-target setup. |
| `choice-thunder-record` | PASS (graded) | not yet run | Review shows both numbered Thunder entries and removing the late bolt leaves the early one. `thunder-record-review-1080p-capture.mp4` |
| `choice-thunder-top` | PASS (graded) | not yet run | The upper target disappears on the early Thunder hit and the HUD reads 1/1 and Valid 1. `thunder-top-1080p-capture.mp4` |
| `choice-thunder-any` | PASS (machine) | not yet run | Late Thunder from the matched floor pose finished the middle target at 1/1 under Any hit. |
| `choice-thunder-wrong` | PASS (graded) | not yet run | Late Thunder flashes on the intact middle target and raises Wrong. `thunder-wrong-1080p-capture.mp4` |
| `choice-restore` | PASS (machine) | not yet run | The original options, course and pose returned. The saved layout and scratch-file ledger were checked. |

## Recordings, playback and drills

Packet `hw-recordings` · 11 rows and one optional hot-list check

| Row | Eden | Switch | Observation |
| --- | --- | --- | --- |
| `recordings-training` | PASS (machine) | not yet run | Enter Training for the recording tests. |
| `recording-popup-roles` | PASS (machine) | not yet run | The popup opened, switched from player to CPU and back, closed and restored the starting role. |
| `recording-hot-five` (#30, optional) | PASS (graded) | not yet run | On v0.5.3, cold Macro 1 moved to the first row. The native hot list changed from 6, 5, 4, 3, 2 to 1, 6, 5, 4, 3. Y changed Place first from Off to On and kept the same selection and index bytes. The original flight restored the settings at title close. Live restoration in the revised row awaits confirmation. |
| `recording-player-take` | PASS (graded) | not yet run | The player recording indicator appears. The reopened player tab lists the Pikachu recording and its matching start. `record-player-1080p-capture.mp4` |
| `recording-player-replay` | PASS (machine) | not yet run | The early stop interrupted loop one and the second completed pass increased damage beyond the first. |
| `recording-cpu-take` | PASS (graded) | not yet run | The CPU recording tint appears. The CPU tab lists the new Link recording and matching start and the player entry remains. `record-cpu-1080p-capture.mp4` |
| `recording-mash-interrupt` | PASS (machine) | not yet run | A real hit interrupted CPU playback, followed by a jump and return to grounded idle. |
| `recording-joint` | PASS (machine) | not yet run | CPU-only playback moved Link while P1 stayed idle. Joint playback drove both attacks and registered damage. |
| `recording-chain` | console-only | not yet run | Submitting the chain name closed the Eden keyboard without writing the named macro. |
| `recording-live-combo` | console-only | not yet run | Submitting the combo name closed the Eden keyboard without writing the named combo. |
| `recording-combo-grade` | console-only | not yet run | The drill needs the named combo file from recording-live-combo. |
| `recording-mismatch` | PASS (graded) | not yet run | Read the mismatch header and highlighted choice. The strip hides during the prompt and returns afterward. `mismatch-cancel-1080p-capture.mp4`, `mismatch-keep-1080p-capture.mp4`, `mismatch-switch-1080p-capture.mp4` |

## Solo room admission and return

The first v0.5.3 boot timed out before title. The second reached Training and ran `solo-room-entry`. On return, Training was highlighted in Games & More while the route expected stage select. Those two boots ended before Waiting.

The first follow-up reached top-level Main, Local Wireless and a single-host Waiting room. `solo-room-entry` passed. The old `solo-room-speed` check still required the fighter-manager values from the loading phase after the room had settled. The bridge returned 85 replies in 14.47 seconds, showing the same Waiting host with one member, no join request, and a live practice CPU. The final request timed out. The runner stopped before any speed change.

The settled-room follow-up on Yoga used TrainingRooms v0.5.3 and playbook `66dd777a`. Entry and Speed passed from native reads and reviewed pictures. The six Game speed cues in `solo-room-five-game-speeds-1080p-capture.mp4` show x1, 2/3, 1/2, 1/4, 1 Frame and restored x1 in one Waiting room. Practice CPU callbacks were 60.31, 40.67, 30.42, 15.07, 0 and 61.41 per second. Eden reported median game FPS of 59.97 and 59.99 in the two x1 windows. The native MP4 captured at 60.00 FPS with zero drops, and no compiler was observed during the timed speed windows.

`solo-room-items` enabled Lobby Items and confirmed the saved On setting. All 87 native item-manager samples in the 65-second window were empty. The runner restored Off and stopped before the partner panel, the motion and Leave dependency, and the return to Training. The earlier graded motion and Leave result remains in the console row table.

The final solo-room flight used the same v0.5.3 release on Yoga and playbook `1dd33ff9`. Entry passed again. Stock Main had Games & More focused at 07:51:11 UTC, and the registered 07:51:47 UTC picture shows P1 Ready, three Waiting seats and a separate practice fighter. Fresh native reads identify a Waiting host with one member out of eight and no request on that boot.

Panel opened on Automatic and Attack. The row required explicit 1 and Stop, so it reached no partner edit, exchange or Reset. The handback picture still showed the stock panel open. The runner left Input Display on Frame strip and Frame Advantage On, then stopped game input. Down restored the disposable profile. Motion, Leave, Training Return, re-entry and the Items trace did not run. The separate graded Speed flight and earlier 65-second Items observation still apply.

On v0.5.3, `solo-first-entry` reached Local Wireless fighter select. The bridge returned unknown for the input owner, dialog, local token and fighter. The recorder shows the stop before Mario was selected. The candidate bridge also withholds the input owner on this screen.

Seven later rows require that selection: `solo-first-hitboxes`, `solo-combo-rename`, `solo-first-leave`, `solo-big-entry`, `solo-room-eggs`, `solo-big-course` and `solo-big-leave`. All eight Eden rows are blocked on the bridge. Their Switch verdicts are unchanged.

For isolated checks, `solo-big-entry` is a variant, not in the default run (represented by `solo-first-entry`), and `solo-big-leave` is a variant, not in the default run (represented by `solo-first-leave`). Both run when a Big Battlefield course needs them. The change-stage chain also checks stage restoration.

## Paired Local Wireless

The Eden status for all six rows is **needs a person at the fighter select (Join rule)**. The released and candidate bridges intentionally leave input ownership and dialog state unknown on Local Wireless stage and fighter select. The candidate adds the native names needed for Join. The earlier candidate attempt stopped before selecting the host fighter, and the new paired flight was deferred to an attended session.

`ldn-peer-host` needs the fighter selection before the host can reach Waiting. `ldn-rooms-list` and `ldn-native-join` require that host. `ldn-joined-course`, `ldn-guest-eggs` and `ldn-already-joined` require a verified native Join.

## Roster, forms and cycles

Packet `hw-roster` · 28 rows

| Row | Eden | Switch | Observation |
| --- | --- | --- | --- |
| `roster-training` | PASS (machine) | not yet run | Enter Training for the roster tests. |
| `form-byleth-p1` | PASS (graded) | not yet run | Female Byleth and her P1 portrait replace the original, with CPU Link on the right. Compare the initial and wrapped picker portraits. `native-palette-1080p-capture.mp4` Schedule: variant, not in the default run. Represented by `form-koopalings-p1`. |
| `form-corrin-p1` | PASS (graded) | not yet run | Female Corrin and her P1 portrait appear on the left, with CPU Link on the right. Compare the initial and wrapped picker portraits. `native-palette-1080p-capture.mp4` Schedule: variant, not in the default run. Represented by `form-koopalings-p1`. |
| `form-hero-p1` | PASS (graded) | not yet run | The alternate Hero has the circlet, tunic, sword and shield. The portrait and MP meter are on P1. Compare the initial and wrapped picker portraits. `native-palette-1080p-capture.mp4` Schedule: variant, not in the default run. Represented by `form-koopalings-p1`. |
| `form-ic-cpu` | PASS (graded) | not yet run | CPU shows the purple c00 pair, red c04 pair and returning c00 pair with a matching portrait. Compare the initial and wrapped picker portraits. `native-palette-1080p-capture.mp4` |
| `form-ic-p1` | PASS (graded) | not yet run | The Popo-leads tile returns after wrap. The red climber leads the pair and the P1 portrait shows the pair. Compare the initial and wrapped picker portraits. `native-palette-1080p-capture.mp4` |
| `form-inkling-p1` | PASS (graded) | not yet run | The orange tile returns after wrap. The applied blue Inkling matches the P1 HUD. Compare the initial and wrapped picker portraits. `native-palette-1080p-capture.mp4` Schedule: variant, not in the default run. Represented by `form-koopalings-p1`. |
| `form-koopalings-p1` | PASS (graded) | not yet run | The Bowser Jr. tile returns after wrap. Larry appears in the clown car and in the matching P1 portrait. Compare the initial and wrapped picker portraits. `native-palette-1080p-capture.mp4` |
| `form-olimar-cpu` | PASS (graded) | not yet run | CPU changes from Olimar to blue-accented Alph and its HUD reads ALPH. P1 stays Pikachu. Compare the initial and wrapped picker portraits. `native-palette-1080p-capture.mp4` Schedule: variant, not in the default run. Represented by `form-koopalings-p1` and `form-pikachu-cpu`. |
| `form-olimar-p1` | PASS (graded) | not yet run | The applied fighter and P1 HUD change to Alph, with Pikmin on the left and CPU Link on the right. Compare the initial and wrapped picker portraits. `native-palette-1080p-capture.mp4` Schedule: variant, not in the default run. Represented by `form-koopalings-p1`. |
| `form-pikachu` | PASS (graded) | not yet run | The P1 Pikachu body and HUD wear the red flower. CPU Link stays unchanged. Compare the initial and wrapped picker portraits. `native-palette-1080p-capture.mp4` Schedule: variant, not in the default run. Represented by `form-koopalings-p1` and `form-pikachu-cpu`. |
| `form-pikachu-cpu` | PASS (graded) | not yet run | The CPU Pikachu body and HUD wear the red hat. P1 Pikachu stays bareheaded. Compare the initial and wrapped picker portraits. `native-palette-1080p-capture.mp4` |
| `form-pokemon-p1` | PASS (graded) | not yet run | The left fighter and its HUD show Squirtle, Ivysaur and Charizard in order. CPU Link stays on the right. `native-shared-members-1080p-capture.mp4` |
| `form-pyra-p1` | PASS (graded) | not yet run | The left fighter changes from red-haired Pyra to blonde Mythra and the P1 HUD matches each. `native-shared-members-1080p-capture.mp4` |
| `form-robin-p1` | PASS (graded) | not yet run | Female Robin in the black coat and the matching P1 portrait appear beside CPU Link. Compare the initial and wrapped picker portraits. `native-palette-1080p-capture.mp4` Schedule: variant, not in the default run. Represented by `form-koopalings-p1`. |
| `form-steve-p1` | PASS (graded) | not yet run | Orange-haired Alex and the P1 portrait match, with the crafting table on the player side. Compare the initial and wrapped picker portraits. `native-palette-1080p-capture.mp4` Schedule: variant, not in the default run. Represented by `form-koopalings-p1`. |
| `form-villager-p1` | PASS (graded) | not yet run | The pink-haired Villager and flowered dress match the P1 portrait. Compare the initial and wrapped picker portraits. `native-palette-1080p-capture.mp4` Schedule: variant, not in the default run. Represented by `form-koopalings-p1`. |
| `form-wii-fit-p1` | PASS (graded) | not yet run | The short-haired male trainer and P1 portrait replace the female trainer. CPU remains Link. Compare the initial and wrapped picker portraits. `native-palette-1080p-capture.mp4` Schedule: variant, not in the default run. Represented by `form-koopalings-p1`. |
| `cycle-player-enabled` | known product defect | not yet run | On TrainingRooms `22126d5dd`, the first All-list cycle selects the current fighter again. [First-press fix, 58f3fa002](https://git.syntaxbyexample.com/intpa/TrainingRoomsForUltimate/commit/58f3fa002bd931fa30ebce6b7010c8ec29e18f38) |
| `cycle-player-numbered` | PASS (machine) | not yet run | Native fighter identities followed Donkey Kong, Link and Ness back to the original Pikachu. CPU Link stayed unchanged. |
| `cycle-cpu-singleton` | PASS (machine) | not yet run | The singleton Pikachu and parked Donkey Kong both returned twice on the CPU seat. |
| `grey-mii` | console-only | not yet run | The tested console has Brawler and Gunner with Swordfighter disabled. The available Eden saves do not provide that grid. |
| `cycle-cpu-solo` | known product defect | not yet run | The marked CPU step was solo and the unmarked step paired. The native settings check passed. Repeated diagnostic writes rotated away the earlier log prefix. [Diagnostic log fix](https://git.syntaxbyexample.com/intpa/TrainingRoomsForUltimate/commit/8023a6f1f58307f1dc595488560a4ba499e93e22) |
| `cycle-player-solo` | known product defect | not yet run | Direct selection kept the pair. Numbered steps alternated solo and pair and settings restored. Repeated diagnostic writes rotated away the earlier log prefix. [Diagnostic log fix](https://git.syntaxbyexample.com/intpa/TrainingRoomsForUltimate/commit/8023a6f1f58307f1dc595488560a4ba499e93e22) |
| `cycle-six-preloaded` | PASS (graded) | not yet run | From each recorded pad press, count empty CPU-body frames until Dark Samus, Yoshi, Kirby, Fox, Pikachu and Luigi respectively appear. P1 stays Pikachu. `cpu-preload-1080p-capture.mp4` |
| `cycle-preload-comparison` | not repaired | not yet run | Two repair rounds. After returning to Samus, the final run showed `Loaded 8/9 (1 waiting for memory)`. Neither run reached a fresh, zero-cold `Ready 8/8` before the first timed press. |
| `original-climbers-visible` | known product defect | not yet run | The red c04 lead and HUD persisted through pair, solo and pair in `original-climbers-1080p-capture.mp4`. Repeated diagnostic writes rotated away the earlier log prefix. [Diagnostic log fix](https://git.syntaxbyexample.com/intpa/TrainingRoomsForUltimate/commit/8023a6f1f58307f1dc595488560a4ba499e93e22) Schedule: variant, not in the default run. Represented by `original-climbers-owned`. |
| `original-climbers-owned` | PASS (graded) | not yet run | In the c04 applied, solo and pair captures the red lead and HUD remain, while the second hood disappears and returns. `original-climbers-1080p-capture.mp4` |

## Candidate session gate

The opt-in packet `hw-session-gate` expects v0.5.4. Its four test rows are additional to the historical totals above. Each backend needs its own verdict. [Setup, evidence and checkout](../tools/eden-runner/library/packets/hw-session-gate/README.md)

| Row | Eden | Switch | Evidence to check |
| --- | --- | --- | --- |
| `recording-discard-reset` | Pending | Pending | Active CPU take, actual Reset, idle recorder, returned bodies and unchanged library. |
| `recording-discard-quit` | Pending | Pending | Active capture before Quit, Training CSS and same-boot Pikachu/Link re-entry, unchanged library. |
| `recording-discard-load` | Pending | Pending | A native Save owned by this run, both accepted placements while recording, idle capture and unchanged library. |
| `ordinary-smash-session-gate` | Pending, attended | Pending, attended | A credited KO each way, two post-KO fences compared with the positive landing, quiet practice fields and unobstructed HUD, restored rules, Training settings and stock Main. |
