# Shared row results on Eden

These are the results for the TrainingRooms v0.5.1 shared procedures. This table reports the bounded Eden repair pass. PASS includes the gameplay assertion and, where the row calls for it, a person’s verdict on the recorded picture. Use the row ID to select a procedure. The full card lineup was loaded on Eden. Hardware-specific rows are identified below.

[Console testing guide](CONSOLE-TESTING.md) · [Roster, Eggs-ercise, hitbox choice and recordings](PRACTICE-ROW-STATUS.md)

## Results by packet

Counts include the setup rows. The results below cover Eden. A console-only row still needs a hardware run.

| Packet | PASS | Console-only | Needs a person | Known product defect | Not repaired after two rounds |
| --- | ---: | ---: | ---: | ---: | ---: |
| `hw-btt` | 23 | 1 | 14 | 0 | 0 |
| `hw-cpu-vis` | 36 | 0 | 2 | 0 | 6 |
| `hw-saves` | 6 | 0 | 0 | 0 | 2 |
| `hw-roster` | 25 | 1 | 0 | 1 | 1 |
| `hw-recordings` | 8 | 3 | 0 | 0 | 0 |
| `hw-hitbox-choice` | 12 | 0 | 1 | 0 | 0 |
| `hw-eggs` | 14 | 0 | 1 | 0 | 0 |
| `hw-ldn` | 2 | 0 | 6 | 0 | 0 |
| **Total** | 126 | 5 | 24 | 1 | 9 |

## Break the Targets and waiting-room practice

Packet `hw-btt`

| Row | Eden result | Evidence or remaining prerequisite |
| --- | --- | --- |
| `training` | PASS | Both expected fighters reached the requested Training stage. |
| `footer-menu` | PASS | Exact native CPU footer reads 0.5.1 · release ceea2a54. Same take shows Start, Place targets, Paths, Hitboxes, Saved layouts and Run settings. |
| `c1-solid` | PASS | The crosshair stopped at floor, wall and underside. The saved underside point persisted into Ready. |
| `c-signed-retreat` | PASS | Crosshair leaves the lower-left slope on diagonal, down and left inputs while the original red target stays. Native signed outward distances are 17.91783, 12.24730 and 13.19104 world units. |
| `c-face-slide` | PASS | The cursor slid along the floor, side and underside. The largest underside residual was 0.00000491030 world units outward, within the 0.001-unit limit. |
| `c-nearest-surfaces` | PASS | Held L selected floor, side platform and top platform. Moving along the top gave zero inward residual. Release kept the point and A retained the target. |
| `c-exterior-surface` | PASS | Crosshair projects to the finite outer left face at (−79.9856033, −4.0807157), slides tangentially, then moves away after release. The native face and tangent witnesses identify precise contact. |
| `c2-platform` | PASS | Ready kept the target on the platform line. The saved positions matched all five placement cases. |
| `c3-edges` | PASS | The arrow pointed beyond each of the four screen edges. Each off-screen target survived Save and Ready. |
| `c-one-frame-snap` | PASS | The paused platform point held its exact coordinates. A and Save remained pending until ZL committed the second anchor. |
| `placing-controls-and-finish` | PASS | Placement went from three targets to two to zero. Mario’s jab finished the one-target race in three frames. Retry returned to Ready, then the original fighters and settings bytes returned. |
| `b-hover` | needs a person | Hover removed the middle target and Undo removed the newest. Saved-layout and Save text covered the two button labels in the film. |
| `b-grouped-handback` | PASS | B and Plus+B returned from menu and Preview. A fresh B then removed one target. |
| `b-controls` | PASS | Plus, Plus+A and Plus+tilt opened Pause at time zero. Fresh Jab and right-stick inputs started the timer independently. |
| `b-ready-pause-d03` | PASS | An 88 ms Plus opened and closed stock Pause both in Ready and with the game stopped. A fresh A subsequently started the race. |
| `d-paths` | PASS | Preview showed both numbered routes. Breaking the moving target scored 1 of 2 and left the slope target intact. |
| `d-opaque-long-dots` | PASS | Preview showed small white dots and larger gold dots on the selected path. Both targets moved and Back returned to placement at time zero. |
| `d-target-options` | PASS | Target 1 showed half speed and Back and forth Off. Undo and Remove preserved the saved anchors. |
| `f-load-retry` | PASS | Load restored both moving paths. After one hit in 22 frames, Retry showed both numbered targets and a zero clock. |
| `f-one-frame-save` | PASS | The first stepped Preview showed two targets. One Back returned to the placing crosshair and 2/30. The separate first-layout HUD claim remains unverified. |
| `f-step-control` | PASS | Exact native +10/10 idle and +10/10 fresh Preview adoptions. The existing later judgment matches the same runner attempt. |
| `solo-room-entry` | needs a person | The bridge could not identify the named local fighter at room character select. |
| `solo-room-speed` | needs a person | Needs a positively identified solo host and its practice proxy before comparing speed counters. |
| `solo-room-items` | needs a person | Needs the admitted host and matching practice proxy before giving items. |
| `solo-room-panel` | needs a person | Needs the named solo host in Waiting before opening and checking the stock panel. |
| `solo-room-motion` | PASS | A solo host reached Ready with the platform target, observed floor and wall stops, and returned to Main. |
| `solo-room-return` | needs a person | Requires the named waiting-room host before verifying the return to ordinary Training. |
| `cold-btt-set` | PASS | The saved course carried Pikachu Jab #0 and two independently numbered paths, speeds and return settings. |
| `cold-btt-read` | PASS | After a cold start the picker showed Battlefield and two targets. Both starts displayed the saved targets, with the bound positions restored when enabled. |
| `solo-big-entry` | needs a person | Requires ordinary host entry and Leave before changing to Big Battlefield in the same boot. |
| `solo-room-eggs` | needs a person | Needs the named Mario host and proxy on Big Battlefield before starting Eggs-ercise. |
| `solo-big-course` | needs a person | Needs the named host on Big Battlefield before authoring and checking the course. |
| `solo-big-leave` | needs a person | Requires a confirmed Big Battlefield waiting room before testing Leave. |
| `solo-first-entry` | needs a person | Character select did not identify the local input owner for the requested host fighter. |
| `solo-first-hitboxes` | needs a person | The Mario waiting-room fixture could not be established before the hitbox check. |
| `solo-combo-rename` | needs a person | Requires an existing eligible Mario combo for the rename operation. |
| `solo-first-leave` | needs a person | The named Mario room must be entered before this first-visit Leave check. |
| `c-gamecube` | console-only | The controller-style assertion requires an authenticated GameCube pad. |

## Saves and game speed

Packet `hw-saves`

| Row | Eden result | Evidence or remaining prerequisite |
| --- | --- | --- |
| `boot` | PASS | The native title and pinned plugin lineup passed admission. |
| `training` | PASS | Both expected fighters reached the requested Training stage. |
| `v051-EF-SAV-03` | PASS | The 0% and 100% loads showed an empty and a full Limit gauge. The restored fighters, saved positions and original Pikachu selection all matched. |
| `v051-EF-SAV-04` | PASS | Pad entry created the named setup, Restore here returned both fighters, and Save States Off showed its refusal without changing the setup or binding. |
| `EF-SAV-01` | PASS | Consecutive mirrored loads moved Link to the opposite platform and back. Both poses and the original binding matched. |
| `EF-SAV-02` | not repaired after two rounds | Default and saved damage were observed. The last run stopped before the jab at a 9.052955-unit gap, outside the 7 ± 2 setup range. Fixed and varied random damage remain unverified. |
| `EF-SAV-05` | not repaired after two rounds | The lowest sample was the KO itself (status 181), so the row rejected the fall despite the bound Load five frames later. The unbound control did not run. |
| `EF-SAV-06` | PASS | The quarter-speed badge appeared at 15.0 logic ticks/s and disappeared after restoring 59.98 ticks/s. |

## CPU behaviour and displays

Packet `hw-cpu-vis`

| Row | Eden result | Evidence or remaining prerequisite |
| --- | --- | --- |
| `boot` | PASS | The native title and pinned plugin lineup passed admission. |
| `training` | PASS | Both expected fighters reached the requested Training stage. |
| `cpu-hitstun-followup` | PASS | At measured quarter speed, the native trace showed Hit, Jump and Air in order. The row restored normal speed. |
| `cpu-always-dodge` | PASS | Link repeatedly spot-dodged and recovered in place for 430 native frames with both fighters at 0%. |
| `cpu-close-jump` | PASS | Link remained idle when far away. Pikachu jumped up from below the platform, and Link rose 33.84 units with no attack. |
| `cpu-sdi` | PASS | High Out increased separation by 15.39 units versus 11.59 in the control. The two hits dealt different damage. |
| `cpu-clatter` | PASS | The grab lasted 92 observed frames with None and 21 with High. Both fighters separated without damage. |
| `cpu-throw` | not repaired after two rounds | The CPU caught and back-threw P1. The first sampled catch and throw were 52 frames apart, outside the required 54–72, and the samples do not resolve the exact transition. |
| `cpu-pummel` | PASS | Link caught Pikachu and dealt two separate pummel increments. The two flashes and settled damage were visible in the recording. |
| `cpu-falling-aerial` | PASS | The first neutral aerial moved from 19 frames before the apex to five frames after it. |
| `cpu-in-drift` | PASS | Forward Air moved zero units horizontally in the control and 14.20 units toward and past the opponent with In enabled. |
| `cpu-hop-fastfall` | PASS | With matched starting damage, the CPU’s peak fell from 27.80 to 12.72 units and the observed airborne span fell from 41 to 14 frames. |
| `cpu-crouch` | PASS | Link stood, crouched, then stood again. The native statuses were 0, 18 and 0. |
| `cpu-hidden` | PASS | The matched visible and restored jabs each dealt 1.7%. The hidden-body control whiffed and left the CPU at 0%. |
| `display-menu-cycle` | PASS | All five menu tabs appeared before the return to Training. |
| `display-strip-exchange` | PASS | The first exchange showed startup, active, recovery and hitstun. Idle preserved it, then the second hit added new history. |
| `display-save-notice` | PASS | The Save State notice appeared after the native Save chord and the original binding returned. |
| `display-strip-toggle` | PASS | The top strip appeared, disappeared for the Off interval, then returned in the same Training session. |
| `display-jab-notice` | PASS | The jab displayed the independent −10 Frame Advantage notice while the strip was hidden. |
| `display-hud` | PASS | Both portraits, percent panels and fighter pointers disappeared and returned. Training statistics and the strip stayed visible. |
| `display-reset` | PASS | L+R+A cleared 1.7% damage and both history lanes. Both fighters were idle at zero damage on the same frame. |
| `display-hit-hurt-grab` | PASS | The recording shows grey body volumes, pink-red Jab and violet Grab volumes, then clear fighters with the display Off. |
| `display-fireball` | PASS | A pink overlay followed the fireball with Hitboxes On. With it Off, the projectile showed stock orange fire. |
| `display-ganondorf` | not repaired after two rounds | Blue windboxes appeared only with the display On. The olive area and direction line were unresolved, and the trial spacing differed by 1.402495 units. |
| `cpu-attack-angle` | PASS | With the same incoming jab, the CPU’s forward tilt stayed nearly level on Neutral and visibly angled upward on Up. |
| `cpu-air-dodge` | not repaired after two rounds | Both trials produced Air Dodge and the Up trial rose higher, but the matched hit took damage to 57.7576 versus 57.6400 from the same 40% start. |
| `cpu-di` | not repaired after two rounds | The verified Mario/Mario Grid pair was present. The UI provider did not return its active schema after the fighter change, before either DI trial. |
| `cpu-tech-roll` | PASS | After the hit, the CPU flashed and rolled across P1. Native grounded status 104 moved from x 39.978 to 3.227. |
| `cpu-tech-getup` | PASS | Link launched, landed and performed the sweeping getup attack. Seven samples confirmed grounded status 89. |
| `cpu-tech-hide` | PASS | Both trials reached grounded Tech Roll at 67.6%. The CPU body and tag stayed visible with Hide Off, disappeared with Hide On, and returned after the roll. |
| `display-taunts` | PASS | Taunt input left P1 idle with taunts disabled. With taunts enabled P1 entered Up Taunt. |
| `display-scrollback` | PASS | R3 with Left and Right moved the visible history through 0, 15, 30, 15 and 0 frames. A fresh Jab appeared after release. |
| `display-pilot-information` | PASS | The CPU page showed P1 control, CPU pilot plugin and the menu explanation. Settings matched after closing it. |
| `display-olimar` | PASS | At reduced capture pace the film still shows outlined Pikmin and a moving grab volume with the display On. Both trials show a successful grab. |
| `display-mario-wind` | needs a person | F.L.U.D.D. showed separate blue discs, but the Cape recording did not establish the olive volume and direction line. |
| `display-mario-dodge` | PASS | Mario changed from grey to yellow during spot dodge and roll, then returned to grey. |
| `cpu-autonomous-rolls` | not repaired after two rounds | All 67 Forward-trial samples showed status 32. The row could not distinguish completed rolls or advance to the Backward comparison. |
| `display-direction-art` | PASS | DI showed blue art and Up ×1. SDI showed separate white art and Up ×1. |
| `display-ridley-shape` | PASS | Both forward tilts hit for 16.3%. The linked tail volumes were visible only with Hitboxes On, including at the reduced capture pace. |
| `display-samus-shape` | needs a person | The tether pulled its target. The added capsule could not be distinguished from the native tether effect in this recording. |
| `fighters-give-items` | PASS | Pikachu held Daisy’s Bob-omb and Wario’s Bike. The thrown bike remained on the floor. |
| `fighters-respawn` | not repaired after two rounds | The film shows both respawn outcomes. The Off sample missed the KO callback, so the required comparison of the two KO heights could not be made. |
| `display-stick-directions` | PASS | The strip showed Left, Right and Down. A separate right-stick attack added the right arrow and attack chip with the left-stick lane empty. |
| `display-action-chips` | PASS | Attack, special, jump and shield showed four distinct chips. Up-right appeared beside the attack chip. |

## Local Wireless

Packet `hw-ldn`

| Row | Eden result | Evidence or remaining prerequisite |
| --- | --- | --- |
| `ldn-peer-host` | needs a person | At the native character select, the bridge could not identify the input owner for the requested host fighter. |
| `ldn-rooms-list` | needs a person | The paired packet requires a confirmed named host before the guest opens its room list. |
| `ldn-native-join` | needs a person | The paired run needs a clean link and two confirmed local fighters before sending the guest request. |
| `ldn-joined-course` | needs a person | Both players must have confirmed native membership before the guest can save and restore a course. |
| `ldn-guest-eggs` | needs a person | The guest must join the host room before it can record a trace and break an egg. |
| `ldn-already-joined` | needs a person | Requires two confirmed members ready in the same room before starting and returning from a match. |
| `pretitle` | PASS | The muted local-wireless boot passed its pre-title checks. |
| `stock-main` | PASS | Start reached the native Main menu. |
