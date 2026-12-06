# Training speed and stopwatch

This Eden packet covers TrainingRooms ledger #81 and #83 on the released v0.5.3 card. It enters offline Battlefield Training as Pikachu versus Link through the standard full-card admission. Use the default R + D-pad Up binding, a quiet timed-test host, native MP4 recording and the instance's working full-screen screenshot target.

| Row | Native evidence | Picture read |
| --- | --- | --- |
| `training-speed-rates` (#81) | Same two live fighters and boot. Read the native popup selection and close it before each sample. Keep the advancing CPU callback count and native wall time at ×1, ⅔ and ½. Compare ×1 with the sighted game FPS at its closed-popup cue, then compare each slowed rate with measured ×1. Each rate ratio must be within 0.08 of its expected value. | Optional corroboration is in `training-speed-rates-1080p-capture.mp4`. The rate verdict comes from the callback samples. |
| `training-speed-stopwatch` (#83) | Check the selected speed at each native step and capture after the popup closes. | Read the stopwatch at the named `hud-two-thirds`, `hud-half`, `hud-quarter`, `hud-one-frame`, and `hud-one-and-half` stills. At `hud-normal`, verify it has disappeared from the visible vanilla damage HUD. Use the matching movie around each cue to check that the screenshot shows the intended closed-popup state. |

Both rows save the observed starting choice and restore it through the same native control, including when an assertion fails after a speed change. Each row retains its own original MP4, recorder receipt, native selection and restoration receipts. The stopwatch row stays pending until all six runner-captured stills are graded.

From the playbook checkout, materialize into a new directory. Use your admitted instance key in place of `offline` if it differs.

```text
python3 -I -B tools/eden-runner/library/packets/tr-smoke/materialize.py PACKET --packet tools/eden-runner/library/packets/hw-training-speed --instance offline --tree RELEASE-SOURCE --commit RELEASE-COMMIT --nro-sha256 RELEASE-NRO-SHA256 --pins tools/eden-runner/library/card-pins-v053.json
python3 -I -B tools/eden-runner/runner.py dry-run PACKET/rows.json
python3 -I -B tools/eden-test/eden_test.py all --from PINNED-NONTRACE-CONFIG.json --label RUN-LABEL --owner "Operator Training speed" --rows PACKET
```

Use the [shared family admission and checkout](../../../../eden-test/README.md#run-a-shared-family-on-eden). On a qualified existing guest that already passed `training`, either effect row can run independently using its ID with the documented `remote … run --rows` command.

Record each observed stopwatch still against its row receipt using its captured filename. Use a separate read for each of the six named captures.

```text
python3 -I -B tools/eden-runner/runner.py record-read PACKET/rows.json --out RUN-OUTPUT --rows training-speed-stopwatch --reader READER --verdict PASS --text "WHAT WAS VISIBLE" --still RUN-OUTPUT/training-speed-stopwatch/CAPTURE.png
```

Run the focused offline checks with `python3 -I -B tools/eden-runner/library/packets/hw-training-speed/test_training_speed.py`.
