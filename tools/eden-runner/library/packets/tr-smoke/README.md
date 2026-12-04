# Native Battlefield smoke

The same packet drives Training Rooms with Pikachu and Link on Battlefield. It performs TR Save, displaces P1, performs TR Load, and requires the slot file, both placement acknowledgements, and a fresh native read of both fighters to agree at f32 precision. Run the rows in manifest order. Row C starts on an empty course. A records the trace used by E. D authors the layout that F loads and retries.

## Materialize and dry-run

From the playbook checkout in PowerShell, use a separate fresh packet directory for each backend. Supply the real local Training Rooms git tree, its full release commit and the exported 21-plugin `card-pins.json` used by admission. Both packets must use the same pins. The template's stored hashes identify the historical development fixture. Materialization replaces its target with your accepted target. The image classifier uses the original 16:9 geometry and needs qualification on the capture used for scoring.

```powershell
$runner = (Resolve-Path tools/eden-runner).Path
$packet = Join-Path $runner 'library/packets/tr-smoke'
$tree = $env:TR_SOURCE_TREE
$commit = $env:TR_RELEASE_COMMIT
$pins = $env:TR_CARD_PINS
$sha = (Get-Content -Raw $pins | ConvertFrom-Json).plugins.'libtraining_rooms.nro'
$run = $env:TR_RUN_DIRECTORY
& /usr/bin/python3 -I "$packet/materialize.py" "$run/flight" --instance sw --hardware --tree $tree --commit $commit --nro-sha256 $sha --pins $pins
& /usr/bin/python3 -I "$runner/runner.py" dry-run "$run/flight/rows.json" --out "$run/out"
```

For Eden use a fresh run, replace `--instance sw --hardware` with `--instance offline` or the owned Eden instance key, and run the same dry-run. On Windows use the project Python executable. The dry-run needs the released commit available in the target source tree. On a staged-only host use the runner's normal stage-target workflow.

## Admitted session

Put `parity-session.json` at the run root, adjacent to `instances.json`. Its required `layout_inventory` and `save_inventory` objects map **every original** `layouts/*.json` and `saves/*.json` to its lowercase SHA-256. The admitted hardware session also verifies both full inventories at checkout. Use an empty object only for a verified empty inventory. On hardware, Up also consumes the same stage pins and the independent card verification receipt, firmware, mode, TR version and guard mask. Up owns the bridge session and fixture backup. The runner cross-checks its staged release against the physical admission journal. On Eden the runner verifies all installed plugin hashes and saves volume 0 before boot.

For physical Up, prepare the inventory with `parity_admission.py EXPOSED_CARD_ROOT` while the operator exposes the card. Keep a separate copy of the originals. In `parity-session.json` also supply `cold_title`, a current image gate with the absolute `reference` path, its lowercase `sha256`, the reference `frame` dimensions, `roi` and a calibrated `tolerance`. Qualify a positive Title still and a negative neighboring screen on the dock capture. Start the single Skyline capture before the game emits the fresh boot-default-Off line. The first cold chord is sent only after both that line and the Title picture agree. After the native hello and state replies, Up backs up fixtures. Down independently verifies settings, numbered slots and the recording index. When the operator exposes the card again, run the inventory tool with `--boot BOOT_ID` and supply the new receipt to `switch_hw.py release-layout RUN --receipt RECEIPT`.

After admission, invoke the runner with the same output location so the row hooks can find the session and its receipts.

```powershell
& /usr/bin/python3 -I "$runner/runner.py" run "$run/flight/rows.json" --instances "$run/instances.json" --out "$run/out"
```

Hardware uses one serial instance, an already-launched native Title/Main, the physical pad and an owned OBS session with confirmed file splits. Failed file transfers, absent readbacks and missing media stop the affected row. `parity-course-cleanup.json` at the run root tracks newly authored paths from just before Save until the file hash is known. Use it during independent checkout along with the complete original inventory. Also verify that all named saves match their original inventory, including the absence of any new files. The bridge limits a single file transfer to 1 MiB, including `events.log`.

## Scoring

| Row | Native checks and clip read |
| --- | --- |
| A | Six main BTT rows, the fresh and recorded Hitboxes menus, first recorded Jab frame. Read the exact release footer on the CPU-page still. |
| B | Placement status, Ready at zero, both sticks through menu ownership, stock Pause combinations, first jab and right-stick start, then Retry. |
| C | Correct CPU and live BTT settings. Per-case cursor at A, immediate and settled count, saved positions and post-Plus Ready. Read native refusal text and visible edge pointers in the marked interval. The exact-line test requires the L11 f32. |
| D | Clipped slope endpoint, both authored paths, speed and direction, native Preview and the moving-target break. The long-route supplement uses two unobstructed strokes, each spanning at least 24 world units, so the reader can distinguish moving markers from their discs. |
| E | With Projectiles On, upper-platform Thunder reaches the high target and leaves two stable native helper identities intact. The selected Jab breaks the separate low disc. Any hit then accepts the same high Thunder, and restoring Any selected rejects it again. Review verifies persisted identities, individual removal and confirmed clear. Read the wrong-hit counter and both discs. |
| F | Load uniquely identified saved course, compare everything except last-used metadata, verify Retry returns Ready/0. One Frame checks deferred Save and Preview ordering after native step, then compares both target counts and the f32 anchor pair in independent native saves before and after Preview Back. The Preview event is emitted once per boot. |

The runner leaves every test row `RAN-UNVERIFIED` until a reader checks its actual film and records the result with a retained still. For example, once the B clip has been checked, use the actual reader, verdict, observation and still path.

```powershell
& /usr/bin/python3 -I "$runner/runner.py" record-read "$run/flight/rows.json" --out "$run/out" --rows b-controls --reader $reader --verdict $verdict --text $observation --still $still
```

Eden's optional `--eden-diagnostics` records Eden stock factory and lottery tracepoint counters around the wrong cast and, on the exact historical 14330 Ally binary, placement outline-cache data. Shared helper identity reads use a bounded bridge peek against the stock 13.0.5 factory byte guard. These records are extra observations. Hardware scoring uses the shared input, state, layout, event and film checks. OBS frame counts measure capture. The practice timer supplies the gameplay clock assertions.
