# Console testing

Use the shared runner to execute the same native rows on a physical Switch and in Eden. A console grade requires the pinned card release, actual pad input, fresh bridge facts, and a visual review of any claimed picture. Keep the console, dock capture, pad and card access with one rig owner from handover through checkout.

## TrainingRooms practice packets

Each family guide names the prerequisites, pad actions, native observations and files the session restores. Its catalog links the individual procedure to the original console receipt.

| Family | What the rows exercise | Guide |
| --- | --- | --- |
| Eggs-ercise | Selected and wrong hits, Random labels, the CPU target, projectiles, timed bests and a settings read after a real restart | [Eggs-ercise](../tools/eden-runner/library/packets/hw-eggs/README.md) |
| Break the Targets hitboxes | Record and edit a jab, browse and clear its selected parts, then compare specific Thunder contacts at two target heights | [Hitbox choice](../tools/eden-runner/library/packets/hw-hitbox-choice/README.md) |
| Recordings, macros and drills | Record on either fighter, replay, interrupt, chain owned recordings, make a live combo and read its drill grade | [Recording and combo procedures](../tools/eden-runner/library/packets/hw-recordings/README.md) |
| Character cycles and forms | Check fighter and costume changes, Solo Popo, the original CSS fighter, and matched preload-on/off transitions | [Character cycles and forms](../tools/eden-runner/library/packets/hw-roster/README.md) |

## Prepare the session

1. Select the rows and variants for this release. Use the checked-in packet and its qualified starting fixtures, build pins, recorded inputs and shared route gates. Name screen or fixture dependencies so another owner can tell which rows can continue after a stop. The [native smoke packet](../tools/eden-runner/library/packets/tr-smoke/README.md) shows the shared row structure. Run backend dry-runs and retain the actual Eden row receipts for new shared procedures.
2. Stage the exact game/update, plugin SHA-256s, expected card inventory and bridge version/ABI/guard mask. Prepare an independent local copy and hash inventory of every original file and directory the rows can alter. Declare the temporary bridge, any run-owned names and the restoration scope. Existing backups, unlisted paths and other card content stay outside the transaction. Pin the pad firmware and mode, the Skyline log source, the bridge endpoint, and the OBS Switch scene, program and output volume.
3. Prepare the private session file and dry-run it before handover. Set `rig.navigation_profile` to the copied profile with its pinned native images. Keep those images and rig addresses private. The example lists the native states, reference hashes and compared image regions. The dry-run verifies the declared contract, reference bytes and selected packet offline. Use separate fresh output directories for dry-run and live run. [Session configuration](../tools/eden-runner/library/console-session.example.json) · [Navigation profile](../tools/eden-runner/library/console-navigation.example.json)
4. The operator confirms one rig handover and the authorized card scope before the live command. The user connects and disconnects the Switch, confirms the initial HOME screen and available DBI SD access, and handles physical reseating or manual recovery. Keep credentials out of the session file, handoff and evidence.

```powershell
& /usr/bin/python3 -I -B tools/eden-runner/console_session.py dry-run SESSION.json --out DRY-RUN-DIRECTORY
& /usr/bin/python3 -I -B tools/eden-runner/console_session.py run SESSION.json --out LIVE-RUN-DIRECTORY
```

Use the required [host shell and resource limits](WORKFLOW.md) for these commands. The session uses the canonical runner internally. Keep the live output directory, the session configuration and the journals together. Inspect the last acknowledged phase and observed screen after a stop. Reconcile an ambiguous transaction or action before issuing another write or pad input.

For an Eden rehearsal with a declared file effect, pass `--fixture-session SESSION_DIRECTORY` to `eden_test.py run` before the packet loads the game. Keep the same session directory and private profile across a cold setter/reader pair. Down stops the owned guest and reinstates the original private profile snapshot. The fixture checkout compares the retained terminal TrainingRooms tree with the pre-title baseline before pruning. Checkout can complete when title started but the opening chord never ran. A checkout failure retains the terminal profile and journals for inspection. [Eden fixture checkout](../tools/eden-runner/eden_checkout.py)

### Paired Local Wireless

Use a private Eden peer on the XPS or another admitted host. The shared controller currently owns a Linux peer over SSH. The Ally can serve as the guest using its checked host profile. Prepare the peer with the standard `eden_test.py go --prepare` route. Pin the real network interface, muted release executable, source commit, plugin set and card assets before either title loads. Confirm the two chosen interfaces have reciprocal LAN routes. Each approved room belongs to one host claim and two distinct bridge boots.

For a two-Eden rehearsal, use the guest's staged `paired-session` manifest, binding its seat to `sw` and the host to `peer`. The peer's staged manifest contains the `pretitle` and `stock-main` rows. Run the following on the guest host after its ordinary Up. Point `PEER.json` at the actual prepared host and its owner.

```powershell
& /usr/bin/python3 -I -B tools/eden-test/eden_test.py run GUEST-RUN --fixture-session GUEST-FIXTURE --eden-peer PEER.json
```

For a handed-over console, set the session's `peer` to the private peer JSON and select a packet with `family: hw-ldn`, `mode: paired-session`, `managed_peer: true`, `pair`, `tile_tree` and `bridge_pin`. Use `guest_course: true` to exercise the joined guest’s Save and Load when the waiting-room stage starts with an empty course list. The controller verifies the host ledger token, running executable, installed modules, bridge boot and named room before admitting the guest. Its host films use Eden’s native recorder. At Down the controller collects the host receipts and original films, checks their hashes, and removes the run directory after verification. The December 5 Join-provider candidate can be rehearsed on Eden and included in a physical-format dry-run. Installing it on a Switch requires the operator’s separate authorization. [Peer configuration](../tools/eden-runner/library/console-peer.example.json) · [Local Wireless packet](../tools/eden-runner/library/packets/hw-ldn/README.md)

The BTT cold pair declares the expected first vacant layout name and two Save IDs before input. Match those to the admitted fixture and the outputs of earlier rows. The setter records their actual hashes. After the fresh boot, the reader checks the exact three files and the prior boot identity before pressing a button that changes settings. A conflicting original file or a missing hash yields a setup finding. [Cold course packet](../tools/eden-runner/library/packets/hw-btt/README.md)

### DBI custody and plugin inventories

The default is **operator-exposed**. When prompted, the operator opens DBI and exposes SD-only FTP. The session observes its active screen and verifies the lineup over FTP. After install, the operator exits DBI to HOME. At checkout the session first witnesses Smash closing, asks the operator to expose SD-only FTP again, restores the files, and waits for the operator to exit to HOME. A cold boot that needs checkout uses the same handovers. These waits send no pad input. The session never mounts or ejects storage.

If the operator explicitly authorizes pad-driven DBI for a particular session, record their identity, offset-qualified time and exact words in `rig.dbi_pad_authorization` under `operator`, `authorized_at` and `verbatim`. Set `session` to the absolute output directory authorized for that run. A grant for another directory is rejected. The dry-run records `dbi_mode` in its plan. A dry-run that exercises this optional branch needs its own fixture grant naming the dry-run directory.

Prepare `ftp.baseline` from an independently verified readback of the original plugin directory on the SD. The JSON object has `phase` equal to `verified` and a `files` map with all twenty original NRO filenames. Each value contains its positive integer `bytes` and lowercase 64-character `sha256`. Keep the original readbacks with that receipt. For `rig.pins`, copy those twenty filename/hash pairs into a JSON `plugins` map and add `libssbu_hw_bridge.nro` with the SHA-256 of the separately approved bridge binary. The runner verifies the twenty actual files before installing and reads back all twenty-one before admission. The layouts and saves inventory covers a separate directory.

## Admission and rows

- Claim the rig before live actions. The session starts `/usr/bin/obs` in its own systemd user unit with `CPUWeight=10000`, using the existing OBS profile and scene collection. It verifies the unit invocation, native capture scene, source and recording directory. Close any unrelated OBS process before handing over the rig. The session can reopen its own previously verified invocation during checkout. Verify the independent physical plugin and fixture readbacks. When the operator authorizes the temporary bridge, restrict the FTP transaction to the exposed SD path, verify the staged bytes, and independently reread the complete installed lineup. Keep the original files and inventory available locally for checkout.
- Qualify the actual captured Switch screen, pad firmware, selected mode and neutral state. Start the single Skyline capture before launch. Bind the release’s fresh boot-default-Off install line, the deliberate physical bridge chord, the allowed Title or post-chord Main screen, and the native hello to the same boot and generation. Require matching version, ABI, guards, provider schemas and fresh reply fences. Check the original fixture scope before granting any write-capable setup. A retained open fixture uses the approved read-only admission path and the separate local backup. The inherited guest backup and manifest remain untouched.
- Start another row only from its qualified native scene and fixture. Prefer bridge observations for facts a provider exposes. Check the schema, boot, generation, complete CRC, freshness, owner and any declared advancing frame or revision. A transport ACK confirms the request. A live movement or game effect requires the corresponding native sample. For One Frame, arm the position fence first and correlate both fighters’ callback frame with the physical input. Bridge transport clocks can advance during a simulation hold.
- Use the recorded pad segment and verify the first action, each transition, the actual effect and the stated end condition. Preserve a failed attempt before bounded recovery, continue independent rows where safe and rerun dependent rows only after reacquiring their preconditions. Admit exact known stock dialog handling only when defined in the session and backed by a current seen dialog and approved action. The dialog allowlist covers the native `Unable to join` Close and the pinned system `2618-0502` OK in an active join request, the first host stage-vote OK during room creation, and Yes only for the exact confirmation of an ordered Leave. Require current native evidence, the declared row context and the post-action screen. Keep each hint receipt. Any other dialog or an ambiguous screen stops input and retains the untouched screen, still and reason for operator handback.
- In Local Wireless, verify the intended host and guest in the game. A paired row requires the native request, host approval and actual in-game membership before match Start. An emulator room count or a dispatched pad macro is still an intermediate receipt. Keep a solo room, a paired join, a played match, and the return path as distinct claims. [Shared route gates](ROUTES.md)

## Film and verdicts

Take evidence from the owned OBS Switch program. Capture the qualified starting screen, action and result, and keep the finalized original. One recorder covers the session. The runner splits row files and writes pre/post output and render counters to `recording.jsonl`. The rig samples the actual counters and free space each second in `rig/obs-stats.jsonl`; it refuses to begin or stops the owned recording below 60,000,000,000 free bytes on the recording volume. A stop retains the attempt and blocks further row input. The certifier checks frame count, stream timing, SHA-256 and three sampled decodes. It flags any measured one-second interval in the row with more than five output or render skips. Inspect start, effect and end frames, with up to three visual crop intervals per row. Record any evidence gap and grade what was actually observed. OBS frame rate is capture cadence. For gameplay timing, use the appropriate fenced native simulation evidence. [Video evidence](GIFS.md)

Separate dispatch, setup, runtime result and visual judgment in the report. For a visual row, use the canonical runner’s `record-read` command with the packet manifest, `--out` packet directory, `--rows` row ID, `--reader`, `--verdict`, observed `--text` and `--still` under the row directory. For a cross-row still, name the receiving clause in `visual_captures`, map that clause to `source-row:capture-name` in `visual_capture_sources`, and pass `--capture source-row:recorded-filename` to record-read. The independent clause grades are **PASS**, **PRODUCT FAIL**, **PENDING-SETUP**, **NOT PORTED** and **EXCLUDED**. A row is **PARTIAL** when some clauses pass, others remain open or out of scope, and no clause has a product failure. The raw runner can report **RAN-UNVERIFIED** pending an effect judgment. Reuse an original only where its raw observations cover each cited clause. Report the number and kind of rows in the packet. A screen, configuration or controller variant without its own evidence remains open.

## Checkout

If setup ends before its read-only baseline finishes, use the same recovery command. With no bridge install or title launch recorded, it retires the owned recorder and rig claim, returns to HOME if the DBI handover began, and records that no card write occurred. Ambiguous recorder ownership keeps the claim for reconciliation.

Carry out the scoped cleanup after success or a stop. Close Smash through the witnessed HOME → X → Close path before card checkout. Preserve the close log and inspect it for panic, abort, crash and unmapped accesses. Terminal cleanup uses the full pre-title tree, the exclusive claim and the declared footprint. The footprint contains exact startup and bookkeeping filenames, writable paths declared by the dispatched rows, and exact names reserved before a native Save or Record action. It includes no wildcard over layout, save or recording directories. Leave the inherited bridge backup alone and verify the intended plugin lineup by fresh readback.

Finalize the owned recording, verify the final HOME screen and neutral pad, and stop only the session’s Skyline logger and OBS user unit. Release the rig claim after verification. If checkout is interrupted, keep the claim and journals. For a qualified interrupted session with the game closed and the known card scope available, reopen its persisted claim and recover from its baseline. An unrecognized dialog requires operator handback before recovery input. Recovery first observes the current screen without pressing a button. If DBI is already open and the journal lacks a witnessed software Close for the launched title, retain the claim and reconcile the missing Close. After a verified Close, changed baseline files in scope are restored from the hashed copies. Each in-scope file added since baseline is copied to `data/terminal-removed` and hashed before removal. Checkout compares the final directory entries and file hashes with the full baseline. A change outside the footprint stops physical restoration before any fixture write or deletion and is reported with its path and terminal inventory in `data/restore.json`. An interrupted checkout rechecks the terminal tree and retains prior copy and operation receipts before continuing.

Bridge witnesses bind file content and effects to rows for grading, including diagnostic rotation where observed. Terminal cleanup does not require one. An unwitnessed file inside the footprint is archived and removed if absent from the baseline, with no row grade inferred. The original bytes of files present at checkout are restored when they changed.

```powershell
& /usr/bin/python3 -I -B tools/eden-runner/console_session.py restore-from-baseline LIVE-RUN-DIRECTORY
& /usr/bin/python3 -I -B tools/eden-runner/console_session.py report LIVE-RUN-DIRECTORY
```

Report generation is offline. Keep `results.json` and `RESULTS.md` with packet-level `console-evidence.json`, `CONSOLE-RESULTS.md` and the raw originals, attempts and counters. Record the release pin, boot label, row and clause grades, film integrity, checkout disposition and operator interventions.

## Measured time and booking estimates

Separate rig occupancy, the union of live row intervals, operator interactions and offline work on the critical path. A file can contain setup, a pause, or a blocked interval. Only timestamped interactions support a hands-on total. Recording is normally concurrent with the row. Multiple rows can cite one recording and one setup. During a paired visit, one interval can occupy two rigs. Keep that wall time once in the session clock and charge the overlap to each rig’s booking.

### December 5, 2026 physical sample

The historical session was recipe-driven across the 0.5.0 and 0.5.1 releases. It supplies observed timing for a prior campaign. No full automated console pass has been timed.

| Quantity | Observed | Receipt |
| --- | ---: | --- |
| Minimum observed rig occupancy | 8 h 29 min 50.757 s | First witnessed pad input at 00:15:50.646Z through final restore and HOME verification at 08:45:41.404Z. `rig/receipts.jsonl`, `transients-closed.json`. |
| Recorder wall span | 8 h 23 min 41.379 s | OBS start 00:21:46.780Z through finalized stop 08:45:28.158Z. `recording.jsonl`. |
| Sum of unique MP4 durations | 8 h 23 min 39.583 s | 166 unique, readable finalized originals. Sum `cuts[].stream.duration` keyed by `media`. `film-inventory.json`. |
| First setup window | 14 min 23.309 s | First witnessed pad input through first scored footer cut open at 00:30:13.955Z. Includes rig, DBI, bridge installation, boot, qualification and Training entry. `rig/receipts.jsonl`, `film-inventory.json` label `D01-footer`. |
| Final checkout window | 4 min 33.262 s | Cleanup cut open at 08:41:08.141Z through final HOME/restore receipt. `film-inventory.json` label `v051-cleanup`, `transients-closed.json`. |
| Successful paired visit block | 12 min 37.075 s | OBS boundary clocks, 06:08:32.895Z to 06:21:09.970Z, within the overall session. This is the successful XPS/console block and has separate earlier network attempts. `rows/v051-LDN-67/verdict.json`. |

The receipts are relative to the retained TrainingRooms campaign directory `artifacts/phase23/hw-console/`. Its `MORNING-REPORT.md` counts 117 feature claims across both builds (38 PASS, 26 PARTIAL, 39 PENDING-SETUP and 14 EXCLUDED). The 48 v0.5.0 and 109 v0.5.1 procedure receipts include controls, repeated cases and bound media. The November register is a separate 112-procedure denominator. None of these counts measures hands-on time or the current shared packet’s execution rate.

The 99 passing v0.5.1 procedures cite 96 distinct originals. Taking each recording's opening-to-closing wall interval once gives **4 h 34 min 2.849 s**. All 109 v0.5.1 procedure receipts, including ten pending setups, cite 103 distinct originals totaling **5 h 9 min 22.333 s** of recording windows. These are measured subtotals of the overnight session. Adding its one initial setup and one final checkout to the passing subtotal gives a **4 h 52 min 59.420 s** comparison for repeating those exercised cases under the same conditions. It excludes gaps outside those clips and the additional untested procedures. The successful paired visit is already inside this subtotal. To reproduce the calculation, select the build and grade in `film-inventory.json`, deduplicate by `media` and sum each matching cut's `end - start`.

### Representative pass estimate

For the historical 122-unit planning baseline (116 numbered claims and six integrated smoke groups), budget **about 4 h 52 min to 6 h 48 min** for one representative execution at a prepared native starting state, one measured setup window and one checkout window. This is a scenario obtained by applying measured physical windows to the prior 35/46/41 workload split. The current packet’s count belongs in its own dry-run report. Reclassify new features and expansions before booking.

| Work class | Units | Example observed wall boundaries | Price per unit |
| --- | ---: | --- | ---: |
| Quick menu/check | 35 | Cut open to closed, `EF-DC-01-menu` to `EF-DC-08-hud` | 23.957–36.542 s |
| Action with native readback | 46 | OBS counter bracket, `v051-D03` to `v051-target-options` | 52.017–159.019 s |
| Multi-stage representative | 41 | OBS counter bracket, `v051-path-load` to `v051-EF-FS-04` | 321.029–360.078 s |

Compute each endpoint as `35 × quick + 46 × action + 41 × multi + 863.309 + 273.262` seconds. The quick timings use the named `film-inventory.json` cut end minus start. The other timings use `obs.after.wall − obs.before.wall` in each named `rows/<row>/verdict.json`. The row boundaries already include concurrent native film. The older proxy source is the retained `artifacts/phase23/hw-parity/ESTIMATE-DRAFT.md`.

Add separately booked paired joins, additional cold boots and card exchanges, fixture changes beyond the sampled setup/checkout, remaining feature variants, retries, and any film export or review on the critical path. Avoid counting known overlaps twice. Use the slower concurrent lane plus the serial review when budgeting parallel Eden and Switch work. Unsupported or unqualified rows still need a demonstrated route and an independent time budget. The estimate gives a reservation model. A measured full-pass duration is still open.

### Linux Eden picture source

For a live lifecycle seat, `runner.py run` binds still pictures to its allocated private X display before it hashes the instance file or starts the first row. Stock Main and later gameplay use the same source. For a separate preflight, run `python3 -I -B tools/eden-runner/eden_private_display.py RUN --instance SEAT --token TOKEN` after Up. Copy `state/private-display-SEAT.json` with the original evidence. It identifies the seat, display, claim token and the instance-file hashes before and after binding. The original native MP4 remains the movie evidence.
