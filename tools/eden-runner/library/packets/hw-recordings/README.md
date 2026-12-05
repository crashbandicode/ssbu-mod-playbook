# Recording, playback and combo drills

Training admission measures the active tag's gameplay bindings using physical 155 ms button holds and fenced fighter callbacks. The row reuses a measured button only on the same boot. The packet records the observed bindings in `control-mapping.json`.

Configure your controller, capture source and game files using the [console setup and session command](../../../../../docs/CONSOLE-TESTING.md).


Materialize this packet with `tr-smoke/materialize.py --packet <hw-recordings>`, the admitted source tree/commit, the NRO SHA and the full card pins. The same rows and pad segments run on Eden and on the physical controller. `routes:parity_training` enters stock Battlefield Training as Pikachu and Link.

Run the packet through the parity session so its pre-input data snapshot exists before the first button. `parity-session.json.file_inventory` contains original relative paths and hashes. Each newly allocated file is reserved in `recording-footprint.json` before its pad action. A returned file must pass the bridge's length and SHA checks before entering `parity-owned-files.json`. The macro JSON, position track and named start save belong together. The shared session restores baseline files byte-for-byte after the title closes and removes only new files with their recorded hashes. Keep failed-run receipts intact for `restore-from-baseline`.

The complete plan creates **four recording assets**: two role takes, one chain and one live combo. Those assets occupy **six recording-content paths** (four JSON files and two position tracks). They create **eight data paths**, or **nine if an index is first created**. The count includes two position tracks and two start saves. The existing settings/index can also change and are included in the terminal comparison. `recording-counts.json` reports the actual logical count, created paths, recording bytes and total bytes after each creation. The session limit is eight paths containing recording data and 2 MiB of recordings; each file is checked against 256 KiB.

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
| `recording-combo-grade` | The drill needs the named combo created by the previous row. |

Both the current release (`22126d5d`) and the earlier release (`ceea2a54`) showed the expected text before submission. Plus submitted the chain. A on OK submitted the combo. The release log does not expose the keyboard return value. On console, check the game-written files and their hashes before attempting the dependent playback or drill.

Use `runner.py dry-run` on the materialized plan. Execute the rows in order on an admitted instance with a baseline. The runner records the original native Eden MP4 or physical-session marks for each take. Check actual footage and use `runner.py record-read` for the visual verdict. Select at most three timed crops for each picture-only claim; damage alone never proves a grade, a hidden strip or a keyboard label. FPS samples are tied to cues. Attribute sub-55 samples only when the host telemetry identifies a cause.
