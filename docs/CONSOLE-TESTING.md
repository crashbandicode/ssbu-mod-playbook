# Run the shared tests on a Nintendo Switch

The console runs the same packet steps as Eden. A controller sends pad inputs, reads game state from the test bridge, and records the HDMI output. Use the same test command as Eden and select the Switch backend. Start with a short packet on your first rig.

See the results for each procedure before planning a pass. [Break the Targets, saves, CPU, displays and Local Wireless](CONSOLE-ROWS.md) · [Roster, Eggs-ercise, hitbox choice and recordings](PRACTICE-ROW-STATUS.md)

## What you need

- A docked Switch with Smash Ultimate 13.0.5, the supported Skyline setup and the TrainingRooms release listed in your packet. Keep a local copy of the original SD data before handing over the console.
- An ESP32-S3 wired controller interface flashed with the Switch Remote firmware. Connect its controller end to the Switch and its host serial port to your computer. Record its firmware version, controller mode and serial device name. Linux uses a device path. Windows uses the COM port assigned by Device Manager. [Switch Remote firmware and host client](https://git.syntaxbyexample.com/intpa/ssbu-switch-remote)
- An HDMI capture device, OBS Studio 30 or later with WebSocket enabled, and a recording volume with at least 60 GB free. Make a scene containing one enabled physical capture source, choose MP4 recording, and enter the exact scene, source and directory in the rig config. Under Advanced Output → Recording, set Automatic File Splitting to Manual so the runner can cut each row. With Simple output, run `python tools/host/obsws.py split-enable` from Switch Remote after each OBS restart or Output settings edit.
- A supported Python 3 interpreter with Pillow, Git, FFmpeg and ffprobe on PATH, this playbook, and the Switch Remote host client. Set `rig.switch_remote_dir` to the absolute directory containing `switch_remote.py`, `usbpad.py` and `obsws.py` if the client is outside its default checkout. Install the Python packages in a virtual environment and use its interpreter for both commands. The session uses Python’s isolated mode, which excludes user-site packages. A Linux rig needs user systemd and OBS installed as a native application. On Windows, install PowerShell 7 with the MSI installer, check out Switch Remote commit `f326f0456ca17ae0bb285ea0f46dfbce7bc6f0a0` and install `pyserial==3.5` in the interpreter used by the host client. Use a native DirectShow capture source, open the configured OBS profile and leave recording idle before handover. The controller uses that running instance and stops its own recording at checkout.
- A LAN connection between the console and controller for the Skyline log, bridge and SD-only FTP. A paired Local Wireless test also needs a separate, prepared Eden peer with its own game copy. Ordinary Training rows need no peer.

The Windows serial tests use a simulated port. An ESP32 on a Windows host still needs a supervised first session. Check that the configured COM port reports the expected firmware and controller mode, that a pad press reaches the intended Switch, and that the runner returns the pad to neutral before leaving it unattended. Verify the named capture source and play back the first OBS row cut.

## Configure and check

Copy the session example to a private directory. Paths to input files resolve from that config. Supply your release and bridge binaries, their source trees, the complete plugin inventory, and an output directory on host storage. Keep credentials outside shared files and reports. [Session example](../tools/eden-runner/library/console-session.example.json)

1. Set the console addresses, pad identity and OBS details under `rig` and `ftp`. On Windows set `rig.obs.executable.path` and `rig.obs.executable.sha256` for the OBS process you prepared. Select a packet and a starting fixture you can reproduce. Use its catalog for native prerequisites. [Packet library](../tools/eden-runner/library/packets)
2. Prepare `ftp.baseline` from an independently verified readback of the original plugin directory. Its JSON has `phase` equal to `verified` and a `files` map with every original NRO by filename, positive integer `bytes` and lowercase `sha256`. The current packet expects twenty originals. For `rig.pins`, put those twenty filename-to-hash pairs in a `plugins` map and add the approved `libssbu_hw_bridge.nro` hash. Keep the original files. The runner independently reads and checks the actual lineup before and after the change.
3. Prepare native screen references for your console language, HOME layout and capture source. Capture the positive states in the navigation profile, including each selected action, the title and the post-chord Main screen. Use original 16:9 PNG frames, enter their SHA-256 values, and choose measured regions that distinguish each state from adjacent selections. The example shows the fields and regions for a previously qualified setup. Each reference path must resolve to the original image. Use the two title/Main entries under `rig.parity_session` for bridge admission. [Navigation profile example](../tools/eden-runner/library/console-navigation.example.json)
4. Name any expected new layout, recording or save files in the selected packet. Choose available names and compatible original settings. Set each packet’s `measure_after` to the first Training row where both fighters are available on that boot, or use the managed Join mapping step for the paired packet. Use the real layout and save filenames from the original fixture. A cold setter/reader pair shares one host-side session directory and intentionally launches a second title boot.
5. Prepare a new run and read its offline check. It lists missing local prerequisites and checks the actual packet plans and pinned file hashes. These commands open no pad, OBS, FTP or game connection. Choose a fresh run directory. On Windows use the virtual environment’s `python.exe` in place of `python3` (for example, `.\.venv\Scripts\python.exe`).

```powershell
python3 tools/eden-test/eden_test.py --backend switch new --from rig.json --label first --out runs/first
python3 tools/eden-test/eden_test.py --backend switch check runs/first
```

Without `--out`, the run goes under `eden-runs/LABEL` in your home directory. Select the packets in the session JSON before preparation. The Switch runner uses that recorded selection.

### DBI permission

The operator decides who opens DBI for **this session**. By default the runner waits while the operator exposes SD-only FTP before install and checkout and returns from DBI to HOME afterward. The wait sends no pad input. The runner never mounts or ejects storage.

To authorize the built-in pad route, set `rig.dbi_pad_authorization` with the four string fields `operator`, `authorized_at` (an ISO timestamp with UTC offset), `verbatim` (the operator’s actual go-ahead) and `session` (the exact absolute live output directory). The offline plan reports `operator-exposed` or `session-authorized-pad`. Bind the grant to the absolute run directory passed as `--out`. An offline-only rehearsal can use a simulated grant for its own output path. Copying an old grant into another run fails.

## Run and read the results

At handover, close unrelated rig clients, verify the game is closed at HOME, connect the pad and capture, and confirm which files the selected session may change. Continue a prepared run with Up, then Run, then Down. A local session owner keeps recording and disk supervision active between those commands. Keep the run directory until Down finishes.

```powershell
python3 tools/eden-test/eden_test.py --backend switch up runs/first
python3 tools/eden-test/eden_test.py --backend switch run runs/first
python3 tools/eden-test/eden_test.py --backend switch down runs/first
```

For a fresh session with the same handover, `all --from rig.json --label first --out runs/first` prepares, starts, runs and checks out in one invocation. Use `pace RUN` to see each packet’s recorded row progress.

The controller claims the rig, verifies capture and pad, opens the scoped SD transaction, and reads the full baseline before booting. It adds the pinned test bridge, launches the game, verifies the boot-default-Off log and sends the physical activation chord. Its initial admission is read-only. The inherited bridge backup stays untouched. Training rows measure the actual action bindings on each boot before relying on them.

Pad actions use physical-length holds. A bridge observation qualifies each game transition where available. In One Frame, the step witness is the armed position callback for both fighters. A successful dispatch alone supplies no gameplay evidence. Each row retains its inputs, observations, elapsed time and OBS cut. One recorder spans the session, with individual cuts and skip counters. Certification compares packet timing within 1% and checks three sampled decodes. For a picture claim, read up to three marked moments showing that effect. The runner can leave a row pending a visual read. [Evidence and visual reads](MACROS.md)

The only automatic dialog actions are the qualified join failure Close, the supported network error OK, the host stage hint, and Yes for a specifically ordered Leave. An unexpected dialog stops input and preserves the observed screen. The operator resolves unexpected system dialogs, physical disconnections and ambiguous ownership before recovery.

Open the run’s `RESULTS.md` for row and clause totals. For a single packet, `rows/rows.json` records the shared packet and `out/` contains row verdicts, captures and packet reports. For several packets, each uses `packets/NAME/rows/rows.json` and `packets/NAME/out/`. **PASS** means all required effects and evidence passed. **PARTIAL** identifies the proven clauses and the gaps. **PRODUCT FAIL** records a qualified mismatch. **PENDING-SETUP** identifies a missing fixture or witness. **EXCLUDED** identifies an inapplicable case. A raw **RAN-UNVERIFIED** still needs an effect judgment. An Eden rehearsal checks the port. A claim about the Switch requires a Switch receipt.

### Bridge for a paired session

Use the release receipt to identify the bridge. The existing physical bridge is `82a50521abd3d5178158d5c162234c13c23350b0938c7f44cf083cabbbfcc00b`. The public command currently admits the named-Join provider only for an offline plan. Its first live two-seat qualification is pending, so leave paired rows out of a physical session. The provider for named Join is `5b2d254ad491c1bcc2a1f906c0d69661b77671e816c3d82b650bf08380f4836b`. After that provider has qualified on both seats and a live installation is authorized, supply the original bridge and its exact 21-plugin inventory as `bridge_fallback.source` and `bridge_fallback.pins` in the rig JSON. For a privately precompiled nonpaired packet, also name its old-bridge manifest under `bridge_fallback.manifests`, keyed by packet name.

The new bridge must first reach native Main and ordinary Training and answer the provider reads on that boot. If the smoke fails at a recognized state, the controller closes the game, completes verified checkout, and installs the original bridge through the journaled transaction. The report keeps the reason the paired rows did not run. An unknown screen or unverified checkout requires the operator before any further card action.

### Paired Local Wireless

The configuration below can be checked offline today. Live use requires a successful two-seat provider qualification and an authorized physical bridge pin. Prepare a separately owned, muted Eden peer on a Linux host reachable by SSH. Prepare the peer with the standard Eden runner, including its client under the peer account’s `~/Applications/Eden-GIF/current/tools`. Both seats need matching release and bridge pins and reciprocal LAN routes. Put its run directly under the peer account’s `~/eden-runs`, and enter the actual absolute run and staged-playbook paths, executable hash and named native room. The room name, unique key, focus and readiness are read on the guest through the bridge immediately before a single Join press. The host verifies the named challenger. The guest must still be in its same-boot wait dialog before host approval. Both devices must subsequently report the same network identity and two members, with opposite roles and definite dialogs. Unknown values can settle within the existing deadline. A failed admission does not send another Join press. [Peer configuration](../tools/eden-runner/library/console-peer.example.json) · [Paired packet](../tools/eden-runner/library/packets/hw-ldn/README.md)

The five paired gameplay rows need a person at the guest’s fighter pick. The example session leaves them out. After live use is approved, an attended console run can add an `hw-ldn` packet with `mode: "paired-session"`, `managed_peer: true`, the private pair profile and `manual_guest_pick: true`. Also set the top-level `manual_guest_authorization` object with `session` (the absolute run directory passed as `--out`), `operator`, `authorized_at` (timestamp with UTC offset), and `verbatim` (the go-ahead for this run). For an offline-only rehearsal, use a simulated grant naming that run’s output directory. This permission covers only the guest fighter pick. Keep the guest screen and controller available. The runner selects the named room and checks the named challenger over the bridge. After the host accepts, the runner prints `MANUAL GUEST FIGHTER PICK` with the guest picture. The pilot watches the live guest screen, chooses the fighter expected by the packet and confirms within 90 seconds. The runner observes the return to Waiting. The bridge deliberately reports no input owner for that picker. The runner sends no fighter input there and resumes only with fresh membership evidence from both devices. The receipt separates pilot time from the automated parts of Join. At 90 seconds the attempt expires. The runner can Leave only from a positively identified room state; an unknown screen requires handback. There is no second Join request.

## Cleanup and recovery

The runner closes Smash through a witnessed HOME → Close transition, then reopens the permitted SD scope. It archives newly created in-scope files on the host before removing them from the card. For an existing in-scope file, it restores the pre-session copy. It verifies the complete fixture tree and plugin inventory before release. A change outside the declared footprint stops restoration before any fixture write. The temporary bridge is removed by a journaled transaction. HOME, capture teardown and rig release appear in the session journal. The operator can disconnect hardware after the session reports release.

After an interruption keep the output directory and original config. Recovery reopens the same claim and reconciles the stored transactions. If setup stopped before the read-only baseline finished, it releases only the resources it acquired and records that no card write occurred. An unresolved ownership or Close receipt requires human inspection.

```powershell
python3 tools/eden-test/eden_test.py --backend switch down runs/first
python3 tools/eden-test/eden_test.py --backend switch pace runs/first
```

## How long to reserve

Allow **about 4 h 53 min** to repeat the 99 previously passing v0.5.1 procedures in a one-boot session under comparable conditions. Their 96 distinct physical recording intervals totaled 4 h 34 min 2.849 s. Initial setup took 14 min 23.309 s and final checkout 4 min 33.262 s. The successful paired visit is already included. Add time for additional cold boots, unavailable fixtures, retries or operator handovers. This estimate comes from the recorded physical procedures. A complete automated pass on a new rig has yet to be timed.
