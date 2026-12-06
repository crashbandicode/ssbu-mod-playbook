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

The default packet covers Pro controls. Add `--include-gamecube` only for a session with an approved controller transition. The owner selects GameCube after the Pro One Frame snap row and restores Pro before the remaining Training rows. Qualify the mode from P1’s owned Eden profile or the physical pad’s STATUS, firmware and GC initialization. The packet reads the mode and refuses a mismatch. Run the optional row separately with the native setup already qualified if a controller change requires operator intervention. Report a missing GameCube run separately from the Pro results.

## Admitted session

Put `parity-session.json` at the run root. Its required `layout_inventory` and `save_inventory` objects map **every original** `layouts/*.json` and `saves/*.json` to its lowercase SHA-256. The admitted hardware session also verifies both full inventories at checkout. Use an empty object only for a verified empty inventory. On hardware, Up also consumes the same stage pins and the independent card verification receipt, firmware, mode, TR version and guard mask. The console session owns the bridge lease and first reads and hashes the fixture bytes over DBI. The runner cross-checks its staged release against the physical admission journal. On Eden the runner verifies all installed plugin hashes and saves volume 0 before boot.

For physical Up, prepare the inventory with `parity_admission.py EXPOSED_CARD_ROOT` while the operator exposes the card. Keep a separate copy of the originals. In `parity-session.json` also supply `cold_title`, a current image gate with the absolute `reference` path, its lowercase `sha256`, the reference `frame` dimensions, `roi` and a calibrated `tolerance`. Qualify a positive Title still and a negative neighboring screen on the dock capture. Start the single Skyline capture before the game emits the fresh boot-default-Off line. The first cold chord is sent only after both that line and the Title picture agree. After the native hello and state replies, the console session admits read-only bridge observations. At checkout it closes the game, restores the original fixture bytes over DBI, removes its verified outputs and checks the complete final inventory. When the operator exposes the card again, run the inventory tool with `--boot BOOT_ID` and supply the new receipt to `switch_hw.py release-layout RUN --receipt RECEIPT`.

Run the hardware packet through `console_session.py` with the admitted checkout. For Eden, pass the private fixture checkout to `runner.py` and use the owned run's instances file.

```powershell
$checkout = $env:TR_FIXTURE_CHECKOUT
& /usr/bin/python3 -I "$runner/runner.py" run "$run/flight/rows.json" --instances "$run/state/instances.json" --out "$run/out" --fixture-session $checkout
```

Hardware uses one serial instance, an already-launched native Title/Main, the physical pad and an owned OBS session with confirmed file splits. Failed file transfers, absent readbacks and missing media stop the affected row. The managed session supplies a complete file inventory from its pre-title checkout, including native temporary and backup files. The bridge limits a single file transfer to 1 MiB, including `events.log`.

Before Save, the packet checks the native case-insensitive default name and file ID against the admitted inventory. If a prior numbered label could change the next filename, the packet requires a verified run-owned layout or an inherited plain schema 1 or 2 layout that the released Store will count. An ambiguous prior label stops the Save before input. The chosen `.json`, `.json.tmp` and `.json.bak` must all be absent. The primary is reserved in `parity-course-cleanup.json` and the temporary and backup paths in `parity-file-intents.json`. Normal completion checks the exact native file identity and that both companions are gone. Terminal checkout verifies the inherited tree and keeps a digest-checked copy of any owned output or interrupted-write file before removing it.

The startup warp requires factory Save and Load chords, an empty selected numbered slot for both fighters, and no active named Save binding. Use a disposable fixture with those prerequisites. The warp reserves its new named Save and checks the numbered table’s temporary and backup paths before the Save chord. Managed checkout restores the numbered slots and recording index and retains the new named file in the run's archive. Use the normal owner-bound Close and checkout on success or interruption.

### Qualify the native Layouts Load focus

Use a disposable profile or card, the exact admitted release, and the capture backend and resolution used for the run. Create a scratch layout with the name the packet will author, and another layout with a different name on the same stage. Open each file's action pane with a single A. Read the action pane's full breadcrumb and the second help line directly in the live capture. Keep three stills from the same menu route and capture geometry:

- `load` shows the exact scratch title and the Load focus help, “Puts these targets on the stage. Close the menu to start.”
- `other_title` shows the other scratch file with the same Load help.
- `other_action` shows the exact intended scratch title with Rename focused. Move the cursor to Rename and capture its help line.

Use B to leave each action pane after capture. Store the three PNGs privately, with their lowercase SHA-256 values. Under `parity-session.json.layout_load_refs`, add an entry keyed by scene (`training` or `lobby`) and then by the exact native layout name, including the stage suffix such as `Layout 1 · Battlefield`. That entry contains `frame: [width, height]`, `title_roi: [left, top, right, bottom]` around the full breadcrumb, `action_roi` in the same format around the full second help line, and `load`, `other_title` and `other_action` objects with `reference` and `sha256` fields. Paths may be absolute or relative to the run root. A repeat still of the correct action must match both crops exactly. The other title must change only the title crop, and the other action must change only the action crop. The validator checks exact pixels within the two crops, so a change in capture geometry, rendering, or background inside a crop requires new qualification.

The packet uses inventory order to reach the action pane. A current screenshot from the admitted boot must independently match both qualified crops before the packet confirms Load. Before the final A, the packet checks both replacement companions, reads the selected file again, and verifies that the action pane still has the same focus and acknowledgement. A changed or missing file, an ambiguous title, an occupied companion or a mismatched picture stops Load. If a confirmed Load lost its reply, stopped checkout can recover a file whose only change is an increased native use timestamp. A changed target, route or other course field requires inspection. Keep the action-pane still and the exact diagnostic with the flight.

## Scoring

| Row | Native checks and clip read |
| --- | --- |
| A | Six main BTT rows, the fresh and recorded Hitboxes menus, first recorded Jab frame. Read the exact release footer on the CPU-page still. |
| B | Placement status, Ready at zero, both sticks through menu ownership, stock Pause combinations, first jab and right-stick start, then Retry. |
| C | Correct CPU and live BTT settings. Per-case cursor at A, immediate and settled count, saved positions and post-Plus Ready. Read native refusal text and visible edge pointers in the marked interval. The current native packet checks the finite floor, left and high platforms and exterior wall using Pro L or GameCube R trigger with steering. Match the visible control hint to the controller; the admitted pad must also return its recorded mode and firmware. Reach the L11 line by holding the native snap control, then release at neutral. A requires the unchanged exact f32 centre on a later game frame. Ordinary pad input covers the separate crossings and overlaps. On the left edge, review the uncut menu fade and restored border arrow. |
| D | Clipped slope endpoint, both authored paths, speed and direction, native Preview and the moving-target break. The long-route supplement uses two unobstructed strokes, each spanning at least 50 world units, separated by at least 20, so the reader can distinguish moving markers from their discs. |
| E | With Projectiles On, upper-platform Thunder reaches the high target and leaves two stable native helper identities intact. The selected Jab breaks the separate low disc. Any hit then accepts the same high Thunder, and restoring Any selected rejects it again. Review verifies persisted identities, individual removal and confirmed clear. Read the wrong-hit counter and both discs. |
| F | Load uniquely identified saved course, compare everything except last-used metadata, verify Retry returns Ready/0. The snap-specific One Frame row observes steering before and after a physical step and queues A and Save for the next step. F checks deferred Save and Preview ordering after native step, then compares both target counts and the f32 anchor pair in independent native saves before and after Preview Back. The Preview event is emitted once per boot. |

The runner leaves every test row `RAN-UNVERIFIED` until a reader checks its actual film and records the result with a retained still. For example, once the B clip has been checked, use the actual reader, verdict, observation and still path.

```powershell
& /usr/bin/python3 -I "$runner/runner.py" record-read "$run/flight/rows.json" --out "$run/out" --rows b-controls --reader $reader --verdict $verdict --text $observation --still $still
```

Eden's optional `--eden-diagnostics` records stock factory and lottery tracepoint counters around the wrong cast. Shared helper identity reads use a bounded bridge peek against the stock 13.0.5 factory byte guard. These records are extra observations. Hardware scoring uses the shared input, state, layout, event and film checks. OBS frame counts measure capture. The practice timer supplies the gameplay clock assertions.


The warm Training gate checks three fresh Battlefield/Pikachu/Link samples, advancing native frames, and the labelled run and hitbox settings. In row D, review the literal Preview banner, both moving discs and their unobscured routes. The lower selected T2 route must have distinct larger gold squares, and T1 must have smaller white squares. Inspect F immediately after one Back, again after one second, and after restoring the original course from a different single-target draft. Both rows retain the native saved records alongside the footage.

Pass both `--release-nro PATH` and `--release-elf PATH` to materialize with `--eden-diagnostics`. Materialization verifies the release SHA-256 and compares each initialized segment before it records the two BSS symbols. With Eden diagnostics enabled, the nominated release ELF supplies passive one-byte PATH_MODAL and INPUT_OWNERS observations. PATH_MODAL also covers the path panel, so the literal HUD in the film identifies Preview on both devices. The common post-Pause gate checks native ownership, Ready/0 and the actual fresh attack.

The final solo-room row starts after f-one-frame-save on the Training boot. For Eden, pass --room-port to materialize.py or set room_port in the staged run config, and nominate an up, non-loopback IPv4 network_interface in that config. Setup pins file transport before game.load. The frontend must show one member and the specified UDP port must belong to this lifecycle instance. On Windows the runner matches the recorded eden.exe PID, image and process start time to the operating system's UDP endpoint table.

Physical hosting uses the stock game route and the admitted TCP bridge. It requires fresh same-boot answers throughout the native wireless transition. The historical physical wireless session lost that TCP transport; a console run cannot establish this row if it loses the provider. Return to Main uses the pinned stock Leave inputs. This row exercises one native host and does not exercise joining, host approval or paired room play.

Row C also repeats inward contact on the finite lower-left Battlefield slope before each outward stroke (diagonal, down, left). The receipt retains the polled slot-0 stick words and subsequent neutral, both stills, the target count and the signed outward displacement. Qualify these bridge readings in the first console session.

The following row checks inward movement along Battlefield’s top, left side and underside. Each face has four resting readings and three separate one-frame stick pulses. The receipt ties each cursor position to its slot-0 pulse and neutral before the next pulse. Each position must stay on the same finite face within the measured open-side resting noise and the 0.001 inward limit, and advance in the requested direction. Save and Ready verify the original target survived.
